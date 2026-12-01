"""The SCA gate: preparation, execution wrapper, and the local entry.

Ported from spec/sca_spec.sh, hermetically: trivy is a stub on PATH with
canned reports and a controllable verdict; the database is a fixture file.
The preparation is the orchestrator: it validates every input and computes
the three per-pass argv keys; the wrapper runs the three passes and maps
the exit codes — no validation or policy of its own.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import contracts, sca

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = ("__init__.py", "contracts.py", "sca.py", "local.py")

_TRIVY_STUB = """\
#!/bin/sh
# Stub scanner: records every invocation, writes canned reports and returns a
# controllable verdict (ported from spec/sca_spec.sh).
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

if [ -n "$out" ] && [ -z "${STUB_NO_REPORTS:-}" ]; then
  if [ "$fmt" = sarif ] && [ -n "${STUB_SEVERITY:-}" ]; then
    printf '{"runs":[{"results":[{"ruleId":"CVE-2099-0001","level":"error","message":{"text":"CVE-2099-0001 %s in express"}}]}]}\\n' \\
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
      if [ "$prev" = --ignorefile ] && grep -q '^CVE-2099-0001$' "$arg" 2>/dev/null; then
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
exit "${STUB_REPORT_RC:-0}"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A minimal repository carrying the real gate code and a stubbed tool."""
    root = tmp_path / "repo"
    (root / "ci" / "gates").mkdir(parents=True)
    (root / "bin").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "gates" / module, root / "ci" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "run-sca.sh", root / "ci" / "run-sca.sh")
    cache = root / "cache"
    (cache / "db").mkdir(parents=True)
    (cache / "db" / "trivy.db").write_text("db\n", encoding="utf-8")
    (root / ".trivyignore").write_text(
        "# The exclusion list of both Trivy gates.\n", encoding="utf-8"
    )
    trivy = root / "bin" / "trivy"
    trivy.write_text(_TRIVY_STUB, encoding="utf-8")
    trivy.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci"),
        "TRIVY_CACHE_DIR": str(sandbox / "cache"),
        "STUB_LOG": str(sandbox / "trivy.log"),
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox, **env_extra)
    # The real preparation writes the contract the wrapper consumes.
    contract = sca.prepare(sandbox, env, sandbox / "reports" / "sca.env")
    env.update(contract)
    return subprocess.run(
        [str(sandbox / "ci" / "run-sca.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_local(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", "-m", "gates.local", "sca"],
        env=_gate_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "trivy.log").read_text(encoding="utf-8").splitlines()


def test_prepare_writes_the_contract_from_the_real_repository(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    (cache / "db").mkdir(parents=True)
    (cache / "db" / "trivy.db").write_text("db\n", encoding="utf-8")
    values = sca.prepare(
        REPO_ROOT,
        {"TRIVY_CACHE_DIR": str(cache)},
        tmp_path / "sca.env",
    )
    ignore = str(REPO_ROOT / ".trivyignore")
    shared = (
        "fs --scanners vuln"
        f" --ignorefile {ignore}"
        " --skip-dirs .git,node_modules,.pnpm-store,.trivycache,.semgrep-cache*,"
        "dist,coverage,reports"
        f" --cache-dir {cache} --skip-db-update"
    )
    assert values == {
        "SCA_VERDICT_ARGS": f"{shared} --severity CRITICAL,HIGH --exit-code 1 .",
        "SCA_JSON_ARGS": f"{shared} --format json --output reports/trivy-sca.json .",
        "SCA_SARIF_ARGS": f"{shared} --format sarif --output reports/trivy-sca.sarif .",
    }


def test_prepare_carries_a_vex_file_and_keeps_the_policy_defaults(
    sandbox: Path, tmp_path: Path
) -> None:
    vex = sandbox / "vex.json"
    vex.write_text('{"vex":true}\n', encoding="utf-8")
    values = sca.prepare(
        sandbox, {"TRIVY_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": str(vex)},
        tmp_path / "sca.env",
    )
    argv = " | ".join(values.values())
    assert f"--vex {vex}" in argv
    assert ".semgrep-cache*" in argv
    assert "CRITICAL,HIGH" in values["SCA_VERDICT_ARGS"]
    # The evidence passes carry no severity filter of their own.
    assert "--severity" not in values["SCA_JSON_ARGS"]
    assert "--severity" not in values["SCA_SARIF_ARGS"]


def test_prepare_fails_closed_when_the_cache_is_not_set(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(sandbox, {}, tmp_path / "sca.env")
    assert "TRIVY_CACHE_DIR" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


def test_prepare_fails_closed_when_the_cache_holds_no_database(
    sandbox: Path, tmp_path: Path
) -> None:
    shutil.rmtree(sandbox / "cache" / "db")
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox, {"TRIVY_CACHE_DIR": str(sandbox / "cache")}, tmp_path / "sca.env"
        )
    assert "database" in str(raised.value)


def test_prepare_fails_closed_when_the_ignore_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / ".trivyignore").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox, {"TRIVY_CACHE_DIR": str(sandbox / "cache")}, tmp_path / "sca.env"
        )
    assert ".trivyignore" in str(raised.value)


def test_prepare_fails_closed_when_the_vex_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox,
            {"TRIVY_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": "missing.json"},
            tmp_path / "sca.env",
        )
    assert "VEX_FILE" in str(raised.value)


def test_prepare_rejects_an_unknown_blocking_severity(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox,
            {
                "TRIVY_CACHE_DIR": str(sandbox / "cache"),
                "TRIVY_BLOCKING_SEVERITY": "CRITICAL,EXTREME",
            },
            tmp_path / "sca.env",
        )
    assert "TRIVY_BLOCKING_SEVERITY" in str(raised.value)


def test_wrapper_exits_0_and_writes_the_sarif_report_on_a_clean_graph(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "trivy-sca.sarif").is_file()


@pytest.mark.parametrize("severity", ["HIGH", "CRITICAL"])
def test_wrapper_blocks_on_a_blocking_finding_and_names_it(
    sandbox: Path, severity: str
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY=severity)
    assert result.returncode == 1
    sarif = (sandbox / "reports" / "trivy-sca.sarif").read_text(encoding="utf-8")
    assert "CVE-2099-0001" in sarif


def test_wrapper_reports_a_medium_finding_without_blocking(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="MEDIUM")
    assert result.returncode == 0, result.stderr
    sarif = (sandbox / "reports" / "trivy-sca.sarif").read_text(encoding="utf-8")
    assert "CVE-2099-0001" in sarif


def test_wrapper_blocks_as_a_scan_error_when_the_verdict_pass_exits_2(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL", STUB_VERDICT_RC="2")
    assert result.returncode == 2
    assert "scan error" in result.stderr


def test_wrapper_fails_closed_when_a_blocking_outcome_left_no_report(
    sandbox: Path,
) -> None:
    result = _run_wrapper(
        sandbox, STUB_SEVERITY="CRITICAL", STUB_NO_REPORTS="1"
    )
    assert result.returncode != 0
    assert "reports/trivy-sca.sarif" in result.stderr


def test_wrapper_does_not_block_a_vex_justified_finding(sandbox: Path) -> None:
    vex = sandbox / "vex.json"
    vex.write_text('{"vex":true}\n', encoding="utf-8")
    # VEX_FILE is the job variable: the preparation bakes the --vex pair
    # into every pass's argv, which is what the wrapper consumes.
    result = _run_wrapper(
        sandbox, STUB_SEVERITY="CRITICAL", VEX_FILE=str(vex)
    )
    assert result.returncode == 0, result.stderr
    assert f"--vex {vex}" in " ".join(_argv_log(sandbox))


def test_wrapper_does_not_block_an_ignored_finding(sandbox: Path) -> None:
    (sandbox / ".trivyignore").write_text(
        "# not shipped in the runtime image\nCVE-2099-0001\n", encoding="utf-8"
    )
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 0, result.stderr


def test_wrapper_runs_only_three_passes(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    # The verdict pass, the JSON pass, the SARIF pass — nothing else runs.
    assert len(_argv_log(sandbox)) == 3


def test_wrapper_runs_the_verdict_pass_with_blocking_severities(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    verdict_invocations = [
        line for line in _argv_log(sandbox) if "--exit-code" in line
    ]
    assert len(verdict_invocations) == 1
    assert "--scanners vuln" in verdict_invocations[0]
    assert "--severity CRITICAL,HIGH" in verdict_invocations[0]


def test_wrapper_keeps_every_severity_in_the_report_passes(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    report_invocations = [
        line for line in _argv_log(sandbox) if "--exit-code" not in line
    ]
    assert any("--format json --output reports/trivy-sca.json" in line for line in report_invocations)
    assert any("--format sarif --output reports/trivy-sca.sarif" in line for line in report_invocations)
    assert all("--severity" not in line for line in report_invocations)


def test_wrapper_passes_the_ignore_file_to_every_invocation(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    argv = _argv_log(sandbox)
    ignore = str(sandbox / ".trivyignore")
    assert all(f"--ignorefile {ignore}" in line for line in argv)


def test_wrapper_skips_tooling_caches_and_generated_outputs(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    argv = " | ".join(_argv_log(sandbox))
    assert "--skip-dirs" in argv
    assert ".semgrep-cache*" in argv


def test_local_entry_chains_preparation_tool_and_verdict(sandbox: Path) -> None:
    result = _run_local(sandbox)
    assert result.returncode == 0, result.stderr
    contract = (sandbox / "reports" / "sca.env").read_text(encoding="utf-8")
    assert "SCA_VERDICT_ARGS=" in contract
    assert "--severity CRITICAL,HIGH --exit-code 1" in contract
    assert (sandbox / "reports" / "trivy-sca.sarif").is_file()


def test_local_entry_fails_on_a_blocking_sample(sandbox: Path) -> None:
    result = _run_local(sandbox, STUB_SEVERITY="HIGH")
    assert result.returncode == 1
