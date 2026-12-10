"""The secrets gate: preparation, execution wrapper, and the local entry.

Ported from spec/secrets_spec.sh, hermetically: kingfisher is stubbed on
PATH and the gate runs against sandbox repositories. The preparation is the
orchestrator: it validates every input and computes the complete tool argv
(SECRETS_SCAN_ARGS); the wrapper word-splits that argv, runs the tool, and
maps the exit code — no validation of its own.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from gates import contracts, secrets

REPO_ROOT = Path(__file__).resolve().parents[4]

_GATE_MODULES = ("__init__.py", "contracts.py", "secrets.py", "local.py")

_VALID_IGNORE = "# one glob per line\n\n.git\nreports\n"

_BASE_ARGS = "scan . --no-validate --format sarif --output reports/kingfisher.sarif"

_KINGFISHER_STUB = """\
#!/bin/sh
{
  for arg do
    printf '%s\\n' "$arg"
  done
} >> "$KINGFISHER_LOG"
if [ "${KINGFISHER_STUB_REPORT:-1}" = 1 ]; then
  printf '{"runs": []}\\n' > reports/kingfisher.sarif
fi
exit "${KINGFISHER_STUB_EXIT:-0}"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A minimal repository carrying the real gate code and a stubbed tool."""
    root = tmp_path / "repo"
    (root / "ci" / "common" / "gates").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "src").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "common" / "gates" / module, root / "ci" / "common" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-secrets.sh", root / "ci" / "common" / "wrappers" / "run-secrets.sh")
    (root / ".kingfisherignore").write_text(_VALID_IGNORE, encoding="utf-8")
    kingfisher = root / "kingfisher-stub"
    kingfisher.mkdir()
    stub = kingfisher / "kingfisher"
    stub.write_text(_KINGFISHER_STUB, encoding="utf-8")
    stub.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'kingfisher-stub'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci" / "common"),
        "KINGFISHER_LOG": str(sandbox / "kingfisher-argv.log"),
    }
    env.update(extra)
    return env


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "kingfisher-argv.log").read_text(encoding="utf-8").splitlines()


def _run_wrapper(
    sandbox: Path, staged: bool = False, **env_extra: str
) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox, **env_extra)
    # The real preparation writes the contract the wrapper consumes.
    contract = secrets.prepare(
        sandbox, env, sandbox / "reports" / "secrets.env", staged=staged
    )
    env.update(contract)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-secrets.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_local(sandbox: Path, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", "-m", "gates.local", "secrets", *args],
        env=_gate_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


# --- preparation: the computed argv ------------------------------------------


def test_prepare_computes_the_default_argv_from_the_real_repository(
    tmp_path: Path,
) -> None:
    contract_path = tmp_path / "secrets.env"
    values = secrets.prepare(REPO_ROOT, {}, contract_path, staged=False)
    # The committed scope file: every entry becomes an exclusion argument.
    real_entries = [
        line.strip()
        for line in (REPO_ROOT / ".kingfisherignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    expected_excludes = " ".join(
        f"--exclude {entry}" for entry in real_entries
    )
    assert values == {
        "SECRETS_BLOCKING": "true",
        "SECRETS_SCAN_ARGS": f"{_BASE_ARGS} {expected_excludes}",
    }
    assert contract_path.read_text(encoding="utf-8") == (
        f"SECRETS_BLOCKING=true\nSECRETS_SCAN_ARGS={_BASE_ARGS} {expected_excludes}\n"
    )


def test_prepare_turns_every_ignore_entry_into_an_exclusion(
    sandbox: Path, tmp_path: Path
) -> None:
    values = secrets.prepare(sandbox, {}, tmp_path / "secrets.env", staged=False)
    assert values["SECRETS_SCAN_ARGS"] == f"{_BASE_ARGS} --exclude .git --exclude reports"


def test_prepare_bakes_the_staged_flag_into_the_argv(
    sandbox: Path, tmp_path: Path
) -> None:
    values = secrets.prepare(sandbox, {}, tmp_path / "secrets.env", staged=True)
    assert values["SECRETS_SCAN_ARGS"] == (
        f"{_BASE_ARGS} --exclude .git --exclude reports --staged"
    )


def test_prepare_omits_the_since_commit_flag_without_a_baseline(
    sandbox: Path, tmp_path: Path
) -> None:
    values = secrets.prepare(sandbox, {}, tmp_path / "secrets.env", staged=False)
    assert "--since-commit" not in values["SECRETS_SCAN_ARGS"]


def test_prepare_adds_the_since_commit_flag_for_a_baseline(
    sandbox: Path, tmp_path: Path
) -> None:
    baseline = "a" * 40
    values = secrets.prepare(
        sandbox, {"BASELINE_COMMIT": baseline}, tmp_path / "secrets.env", staged=False
    )
    assert values["SECRETS_SCAN_ARGS"] == (
        f"{_BASE_ARGS} --exclude .git --exclude reports --since-commit {baseline}"
    )


def test_prepare_treats_an_all_zero_baseline_as_absent(
    sandbox: Path, tmp_path: Path
) -> None:
    values = secrets.prepare(
        sandbox, {"BASELINE_COMMIT": "0" * 40}, tmp_path / "secrets.env", staged=False
    )
    assert "--since-commit" not in values["SECRETS_SCAN_ARGS"]


def test_prepare_rejects_an_ignore_entry_containing_whitespace(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / ".kingfisherignore").write_text(
        "# one glob per line\n.git\nnode_modules internal\n", encoding="utf-8"
    )
    with pytest.raises(contracts.ContractError) as raised:
        secrets.prepare(sandbox, {}, tmp_path / "secrets.env", staged=False)
    assert ".kingfisherignore" in str(raised.value)
    assert "node_modules internal" in str(raised.value)
    assert not (tmp_path / "secrets.env").exists()


# --- preparation: fail-closed inputs -----------------------------------------


def test_prepare_carries_a_false_blocking_value(
    sandbox: Path, tmp_path: Path
) -> None:
    values = secrets.prepare(
        sandbox, {"SECRETS_BLOCKING": "false"}, tmp_path / "secrets.env", staged=False
    )
    assert values["SECRETS_BLOCKING"] == "false"


def test_prepare_rejects_an_invalid_blocking_value_naming_it(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        secrets.prepare(
            sandbox, {"SECRETS_BLOCKING": "maybe"}, tmp_path / "secrets.env", staged=False
        )
    assert "SECRETS_BLOCKING" in str(raised.value)
    assert not (tmp_path / "secrets.env").exists()


def test_prepare_fails_closed_on_a_missing_ignore_file(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / ".kingfisherignore").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        secrets.prepare(sandbox, {}, tmp_path / "secrets.env", staged=False)
    assert ".kingfisherignore" in str(raised.value)


def test_prepare_fails_closed_on_an_ignore_file_without_entries(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / ".kingfisherignore").write_text("# no entries\n\n   \n", encoding="utf-8")
    with pytest.raises(contracts.ContractError) as raised:
        secrets.prepare(sandbox, {}, tmp_path / "secrets.env", staged=False)
    assert ".kingfisherignore" in str(raised.value)


def test_prepare_rejects_staged_and_baseline_together(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        secrets.prepare(
            sandbox,
            {"BASELINE_COMMIT": "a" * 40},
            tmp_path / "secrets.env",
            staged=True,
        )
    assert "mutually exclusive" in str(raised.value)


def test_prepare_rejects_a_malformed_baseline_naming_it(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        secrets.prepare(
            sandbox,
            {"BASELINE_COMMIT": "not a sha"},
            tmp_path / "secrets.env",
            staged=False,
        )
    assert "BASELINE_COMMIT" in str(raised.value)


# --- wrapper: consumes the computed argv, maps the exit code ------------------


def test_wrapper_runs_exactly_the_computed_argv(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert _argv_log(sandbox) == (
        f"{_BASE_ARGS} --exclude .git --exclude reports".split()
    )


def test_wrapper_still_fails_on_a_finding_outside_the_excluded_paths(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, KINGFISHER_STUB_EXIT="200")
    assert result.returncode == 200


def test_wrapper_records_findings_without_failing_when_not_blocking(
    sandbox: Path,
) -> None:
    result = _run_wrapper(
        sandbox, KINGFISHER_STUB_EXIT="200", SECRETS_BLOCKING="false"
    )
    assert result.returncode == 0


def test_wrapper_fails_closed_when_a_findings_run_writes_no_report(
    sandbox: Path,
) -> None:
    result = _run_wrapper(
        sandbox,
        KINGFISHER_STUB_EXIT="200",
        SECRETS_BLOCKING="false",
        KINGFISHER_STUB_REPORT="0",
    )
    # The findings exit is propagated: the job fails even in observe mode.
    assert result.returncode == 200


def test_wrapper_fails_closed_when_a_clean_run_writes_no_report(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, KINGFISHER_STUB_REPORT="0")
    assert result.returncode == 1
    assert "no report" in result.stderr


def test_wrapper_propagates_a_scan_error_even_when_not_blocking(
    sandbox: Path,
) -> None:
    result = _run_wrapper(
        sandbox, KINGFISHER_STUB_EXIT="2", SECRETS_BLOCKING="false"
    )
    assert result.returncode == 2


def test_wrapper_carries_the_staged_scope_in_the_argv(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, staged=True)
    assert result.returncode == 0, result.stderr
    assert "--staged" in _argv_log(sandbox)


def test_wrapper_carries_the_baseline_scope_in_the_argv(sandbox: Path) -> None:
    baseline = "a" * 40
    result = _run_wrapper(sandbox, BASELINE_COMMIT=baseline)
    assert result.returncode == 0, result.stderr
    argv = _argv_log(sandbox)
    assert "--since-commit" in argv
    assert baseline in argv


def test_wrapper_holds_no_validation_of_its_own(sandbox: Path) -> None:
    # The preparation is bypassed (a missing ignore file fails there, naming
    # it): the wrapper must not grow a second copy of that check.
    (sandbox / ".kingfisherignore").unlink()
    env = _gate_env(sandbox)
    env["SECRETS_BLOCKING"] = "true"
    env["SECRETS_SCAN_ARGS"] = _BASE_ARGS
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-secrets.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


# --- local entry ---------------------------------------------------------------


def test_local_entry_chains_preparation_tool_and_verdict(sandbox: Path) -> None:
    result = _run_local(sandbox, "--staged")
    assert result.returncode == 0, result.stderr
    excludes = " ".join(
        f"--exclude {entry}" for entry in (".git", "reports")
    )
    assert (sandbox / "reports" / "secrets.env").read_text(encoding="utf-8") == (
        f"SECRETS_BLOCKING=true\nSECRETS_SCAN_ARGS={_BASE_ARGS} {excludes} --staged\n"
    )
    assert _argv_log(sandbox) == (
        f"{_BASE_ARGS} {excludes} --staged".split()
    )


def test_local_entry_fails_on_a_finding_sample(sandbox: Path) -> None:
    result = _run_local(sandbox, KINGFISHER_STUB_EXIT="200")
    assert result.returncode == 200


def test_local_entry_rejects_an_unknown_gate(sandbox: Path) -> None:
    result = subprocess.run(
        ["python3", "-m", "gates.local", "--bogus"],
        env=_gate_env(sandbox),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "unknown gate" in result.stderr
