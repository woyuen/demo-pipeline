"""The Python tooling helpers (close-audit-findings task 4.2), tested
hermetically with stubbed ``python3``/``pip`` materializing a fake venv on a
sandboxed PATH.

The wrappers here run the whole gate-logic suite (`lint-py.sh`,
`test-py.sh` through `py-tool.sh`), so the property their verdicts ride is
exit-code propagation: a stub tool exiting non-zero makes the wrapper exit
the same non-zero. The missing-``TOOL`` usage error exits 2, and the
bootstrap installs from the pinned ``requirements.txt`` before exec.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

_PYTHON3_STUB = """\
#!/bin/sh
# Stub python3: `python3 -m venv VENV` materializes the fake venv the
# wrapper bootstraps — a stub pip plus the stub ruff/pytest the wrappers
# exec. Any other invocation is recorded and succeeds.
printf '%s\\n' "python3 $*" >>"$PYTHON_STUB_LOG"
if [ "$1" = "-m" ] && [ "$2" = "venv" ]; then
  venv=$3
  mkdir -p "$venv/bin"
  cat >"$venv/bin/pip" <<'EOF'
#!/bin/sh
printf '%s\\n' "pip $*" >>"$PIP_STUB_LOG"
exit 0
EOF
  for tool in ruff pytest; do
    cat >"$venv/bin/$tool" <<EOF
#!/bin/sh
printf '%s\\n' "$tool \\$*" >>"\\$TOOL_STUB_LOG"
exit "\\${TOOL_STUB_RC:-0}"
EOF
  done
  chmod 0755 "$venv/bin/pip" "$venv/bin/ruff" "$venv/bin/pytest"
fi
exit 0
"""

_WRAPPERS = ("py-tool.sh", "lint-py.sh", "test-py.sh")

# The wrapper -> the tool it execs, and the arguments it passes through.
_EXPECTED_INVOCATIONS = {
    "lint-py.sh": "ruff check --cache-dir ci/cache/ruff ci/common/gates",
    "test-py.sh": "pytest ci/common/gates/tests",
}


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    for wrapper in _WRAPPERS:
        shutil.copy2(
            REPO_ROOT / "ci" / "common" / "wrappers" / wrapper,
            root / "ci" / "common" / "wrappers" / wrapper,
        )
    python3 = root / "bin" / "python3"
    python3.write_text(_PYTHON3_STUB, encoding="utf-8")
    python3.chmod(0o755)
    return root


def _run(
    sandbox: Path, wrapper: str, *args: str, **env_extra: str
) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}/usr/bin:/bin",
        "PYTHON_STUB_LOG": str(sandbox / "python.log"),
        "PIP_STUB_LOG": str(sandbox / "pip.log"),
        "TOOL_STUB_LOG": str(sandbox / "tool.log"),
    }
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / wrapper), *args],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _logs(sandbox: Path) -> dict[str, list[str]]:
    logs = {}
    for name in ("python.log", "pip.log", "tool.log"):
        path = sandbox / name
        logs[name] = (
            path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        )
    return logs


@pytest.mark.parametrize("wrapper", ["lint-py.sh", "test-py.sh"])
@pytest.mark.parametrize("rc", [1, 3])
def test_a_failing_tool_propagates_its_exit_through_the_wrapper(
    sandbox: Path, wrapper: str, rc: int
) -> None:
    """The verdict chain the gate-logic job rides: a stub tool exiting
    non-zero makes the wrapper exit the same non-zero — the wrapper never
    swallows the verdict."""
    result = _run(sandbox, wrapper, TOOL_STUB_RC=str(rc))
    assert result.returncode == rc, (result.returncode, result.stdout, result.stderr)


@pytest.mark.parametrize("wrapper", ["lint-py.sh", "test-py.sh"])
def test_a_passing_tool_exits_zero(sandbox: Path, wrapper: str) -> None:
    result = _run(sandbox, wrapper)
    assert result.returncode == 0, (result.returncode, result.stderr)
    assert _logs(sandbox)["tool.log"] == [_EXPECTED_INVOCATIONS[wrapper]]


def test_the_bootstrap_installs_from_the_pinned_requirements(
    sandbox: Path,
) -> None:
    """`py-tool.sh` creates the project virtualenv from python3 and installs
    the exact-pinned tooling from the pinned requirements.txt before exec."""
    result = _run(sandbox, "py-tool.sh", "ruff", "--version")
    assert result.returncode == 0, result.stderr
    logs = _logs(sandbox)
    assert logs["python.log"] == [f"python3 -m venv {sandbox / '.venv'}"]
    assert logs["pip.log"] == [
        f"pip install --quiet -r {sandbox / 'requirements.txt'}"
    ]
    assert logs["tool.log"] == ["ruff --version"]
    assert (sandbox / ".venv" / "bin" / "ruff").exists()


def test_a_warm_venv_skips_the_bootstrap(sandbox: Path) -> None:
    first = _run(sandbox, "py-tool.sh", "ruff", "--version")
    assert first.returncode == 0, first.stderr
    before = _logs(sandbox)
    second = _run(sandbox, "py-tool.sh", "ruff", "--version")
    assert second.returncode == 0, second.stderr
    after = _logs(sandbox)
    # No second venv creation, no second install: only the tool's run is
    # appended.
    assert after["python.log"] == before["python.log"]
    assert after["pip.log"] == before["pip.log"]
    assert after["tool.log"] == before["tool.log"] + ["ruff --version"]


def test_a_missing_tool_is_a_usage_error(sandbox: Path) -> None:
    """No TOOL argument: the usage error exits 2 and nothing is bootstrapped
    (python3 is never invoked)."""
    result = _run(sandbox, "py-tool.sh")
    assert result.returncode == 2
    assert "usage:" in result.stderr
    assert _logs(sandbox)["python.log"] == []
