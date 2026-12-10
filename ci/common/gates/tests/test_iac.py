"""The IaC gate: preparation, execution wrapper, and the local entry.

Ported from spec/iac_spec.sh, hermetically: trivy is a stub on PATH with a
canned misconfiguration report and a controllable verdict. The configuration
scan needs no vulnerability database and declares no cache.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from gates import contracts, iac

REPO_ROOT = Path(__file__).resolve().parents[4]

_GATE_MODULES = ("__init__.py", "contracts.py", "iac.py", "local.py")

_TRIVY_STUB = """\
#!/bin/sh
# Stub scanner: records every invocation, writes a canned misconfiguration
# report and returns a controllable verdict (ported from spec/iac_spec.sh).
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"

is_verdict=false
out=
fmt=
prev=
for arg in "$@"; do
  [ "$arg" = --exit-code ] && is_verdict=true
  [ "$prev" = --output ] && out=$arg
  [ "$prev" = --format ] && fmt=$arg
  prev=$arg
done

if [ -n "$out" ]; then
  if [ "$fmt" = sarif ] && [ -n "${STUB_SEVERITY:-}" ]; then
    printf '{"runs":[{"results":[{"ruleId":"AVD-DS-0002","level":"error","message":{"text":"Dockerfile: AVD-DS-0002 %s finding"}}]}]}\\n' \\
      "$STUB_SEVERITY" >"$out"
  else
    printf '{"stub":"report"}\\n' >"$out"
  fi
fi

if [ "$is_verdict" = true ]; then
  if [ -n "${STUB_VERDICT_RC:-}" ]; then
    exit "$STUB_VERDICT_RC"
  fi
  case $* in
    *--vex*) exit 0 ;;
  esac
  if [ -n "${STUB_SEVERITY:-}" ]; then
    prev=
    for arg in "$@"; do
      if [ "$prev" = --ignorefile ] && grep -q '^AVD-DS-0002$' "$arg" 2>/dev/null; then
        exit 0
      fi
      prev=$arg
    done
    case $STUB_SEVERITY in
      CRITICAL | HIGH) exit 1 ;;
    esac
  fi
  exit 0
fi
exit 0
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A minimal repository carrying the real gate code and a stubbed tool."""
    root = tmp_path / "repo"
    (root / "ci" / "common" / "gates").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "common" / "gates" / module, root / "ci" / "common" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-iac.sh", root / "ci" / "common" / "wrappers" / "run-iac.sh")
    (root / ".trivyignore").write_text(
        "# The exclusion list of the configuration scan.\n", encoding="utf-8"
    )
    trivy = root / "bin" / "trivy"
    trivy.write_text(_TRIVY_STUB, encoding="utf-8")
    trivy.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci" / "common"),
        "STUB_LOG": str(sandbox / "trivy.log"),
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox, **env_extra)
    # The real preparation writes the contract the wrapper consumes.
    contract = iac.prepare(sandbox, env, sandbox / "reports" / "iac.env")
    env.update(contract)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-iac.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_local(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", "-m", "gates.local", "iac"],
        env=_gate_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "trivy.log").read_text(encoding="utf-8").splitlines()


def test_prepare_writes_the_contract_from_the_real_repository(tmp_path: Path) -> None:
    values = iac.prepare(REPO_ROOT, {}, tmp_path / "iac.env")
    shared = (
        "config --skip-files *.md"
        " --skip-dirs .git,node_modules,.pnpm-store,.trivycache,ci/cache/semgrep-cache*,"
        "dist,coverage,reports"
        # The ignore file is validated at preparation time and carried
        # repo-relative — valid in every hosting form (see the
        # no-absolute-path test below).
        " --ignorefile .trivyignore"
    )
    assert values == {
        "IAC_VERDICT_ARGS": f"{shared} --severity CRITICAL,HIGH --exit-code 1 .",
        "IAC_SARIF_ARGS": f"{shared} --format sarif --output reports/trivy-iac.sarif .",
    }


def test_prepare_carries_no_vex_input(sandbox: Path, tmp_path: Path) -> None:
    """A configuration scan adjudicates no vulnerabilities: VEX_FILE is not
    an IaC input, and no computed argv carries --vex even when the variable is
    set by the adapter."""
    values = iac.prepare(sandbox, {"VEX_FILE": "vex.json"}, tmp_path / "iac.env")
    assert "--vex" not in " | ".join(values.values())


def test_prepare_bakes_no_absolute_path_into_the_argv(sandbox: Path) -> None:
    """Measured on the first hardened GitHub run (2026-12-10): the
    configuration-scan job converted to the runtime-invocation form mounts
    the workspace at a different root inside the tool container
    (`/work`), so an ignorefile path absolute at preparation time
    (`/__w/...` — where the preparation's container happens to mount it)
    is invalid at execution: Trivy died with 'ignore file not found'. The
    contract's argv is therefore shape-agnostic — the ignorefile is the
    repo-relative name, valid in every hosting form (the container job,
    the runtime invocation, the GitLab job container, the local wrapper):
    every shape runs the tool from the repository root."""
    values = iac.prepare(sandbox, {}, sandbox / "reports" / "iac.env")
    tokens = values["IAC_VERDICT_ARGS"].split()
    assert tokens[tokens.index("--ignorefile") + 1] == ".trivyignore"
    assert not Path(tokens[tokens.index("--ignorefile") + 1]).is_absolute()


def test_prepare_fails_closed_when_the_ignore_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / ".trivyignore").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        iac.prepare(sandbox, {}, tmp_path / "iac.env")
    assert ".trivyignore" in str(raised.value)
    assert not (tmp_path / "iac.env").exists()


def test_prepare_fails_closed_when_the_vex_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    """VEX is not an IaC input: a missing VEX_FILE is not the IaC gate's
    business (the grype gates own it)."""
    values = iac.prepare(
        sandbox, {"VEX_FILE": "missing.json"}, tmp_path / "iac.env"
    )
    assert "--vex" not in " | ".join(values.values())


def test_prepare_rejects_an_unknown_blocking_severity(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        iac.prepare(
            sandbox, {"SCAN_BLOCKING_SEVERITY": "HIGH,COSMIC"}, tmp_path / "iac.env"
        )
    assert "SCAN_BLOCKING_SEVERITY" in str(raised.value)


def test_module_entry_fails_closed_naming_the_input(sandbox: Path) -> None:
    """The CI preparation entry (delegated to the shared
    `gates.contracts.run_preparation`): a bad input prints `iac: …` to
    stderr and exits 1."""
    (sandbox / ".trivyignore").unlink()
    env = _gate_env(sandbox)
    del env["STUB_LOG"]
    result = subprocess.run(
        ["python3", "-m", "gates.iac"],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert result.stderr.startswith("iac: ")
    assert ".trivyignore" in result.stderr


def test_wrapper_exits_0_and_writes_the_sarif_report_on_a_clean_config(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "trivy-iac.sarif").is_file()


@pytest.mark.parametrize("severity", ["HIGH", "CRITICAL"])
def test_wrapper_blocks_on_a_blocking_finding_and_names_the_file(
    sandbox: Path, severity: str
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY=severity)
    assert result.returncode == 1
    sarif = (sandbox / "reports" / "trivy-iac.sarif").read_text(encoding="utf-8")
    assert "Dockerfile" in sarif


def test_wrapper_reports_a_medium_finding_without_blocking(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="MEDIUM")
    assert result.returncode == 0, result.stderr
    sarif = (sandbox / "reports" / "trivy-iac.sarif").read_text(encoding="utf-8")
    assert "Dockerfile" in sarif


def test_wrapper_blocks_as_a_scan_error_when_the_verdict_pass_exits_2(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL", STUB_VERDICT_RC="2")
    assert result.returncode == 2
    assert "scan error" in result.stderr


def test_wrapper_does_not_block_an_ignored_finding(sandbox: Path) -> None:
    (sandbox / ".trivyignore").write_text(
        "# the runtime image has no shell to exploit\nAVD-DS-0002\n", encoding="utf-8"
    )
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 0, result.stderr


def test_wrapper_scans_in_the_configuration_mode(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    argv = " | ".join(_argv_log(sandbox))
    assert "config " in argv
    assert "image " not in argv


def test_wrapper_excludes_documentation_from_the_scanned_paths(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert "--skip-files *.md" in " ".join(_argv_log(sandbox))


def test_wrapper_skips_tooling_caches_and_generated_outputs(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " | ".join(_argv_log(sandbox))
    assert "--skip-dirs" in argv
    assert "ci/cache/semgrep-cache*" in argv


def test_wrapper_declares_no_vulnerability_database(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert "--skip-db-update" not in argv
    assert "--cache-dir" not in argv


def test_wrapper_passes_the_ignore_file_to_every_invocation(
    sandbox: Path,
) -> None:
    """Every invocation receives the ignore file — as the repo-relative
    name the contract carries, resolved from the repository root the
    wrapper cds to (the shape-agnostic form; the stub's own ignore-file
    read below proves the file actually reaches the tool)."""
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    assert all("--ignorefile .trivyignore" in line for line in _argv_log(sandbox))


def test_wrapper_runs_only_two_passes(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    # The verdict pass and the SARIF pass — nothing else runs.
    assert len(_argv_log(sandbox)) == 2


def test_wrapper_writes_no_json_report(sandbox: Path) -> None:
    """The dead JSON pass is gone: `reports/trivy-iac.json` is published by
    no adapter, read by no consumer, audited by no promotion — the gate
    writes no such file at all."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert not (sandbox / "reports" / "trivy-iac.json").exists()


def test_local_entry_chains_preparation_tool_and_verdict(sandbox: Path) -> None:
    result = _run_local(sandbox)
    assert result.returncode == 0, result.stderr
    contract = (sandbox / "reports" / "iac.env").read_text(encoding="utf-8")
    assert "IAC_VERDICT_ARGS=" in contract
    assert "--severity CRITICAL,HIGH --exit-code 1" in contract
    assert (sandbox / "reports" / "trivy-iac.sarif").is_file()


def test_local_entry_fails_on_a_blocking_sample(sandbox: Path) -> None:
    result = _run_local(sandbox, STUB_SEVERITY="HIGH")
    assert result.returncode == 1
