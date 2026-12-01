"""The container scan gate: preparation, execution wrapper, local entry.

Ported from spec/container_scan_spec.sh, hermetically: trivy is a stub on
PATH, no registry, no network, no database. The scanned target is the staged
digest recorded by the build contract; the registry credentials reach the
scanner through its documented environment variables and appear nowhere.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import container_scan, contracts

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = ("__init__.py", "contracts.py", "container_scan.py", "local.py")

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
SECRET = "sup3rs3cret-registry-password"
IMAGE_PATH = "registry.test/group/project"

_TRIVY_STUB = """\
#!/bin/sh
# Stub scanner: records every invocation (and whether the registry
# credentials reached it through the documented environment variables — the
# values themselves are never logged), writes canned reports and returns a
# controllable verdict (ported from spec/container_scan_spec.sh).
: "${STUB_LOG:?STUB_LOG must be set}"
printf 'TRIVY_USERNAME %s TRIVY_PASSWORD %s\\n' \\
  "$([ -n "${TRIVY_USERNAME:-}" ] && echo set || echo unset)" \\
  "$([ -n "${TRIVY_PASSWORD:-}" ] && echo set || echo unset)" >>"$STUB_LOG"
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
    printf '{"runs":[{"results":[{"ruleId":"CVE-2099-0001","level":"error","message":{"text":"CVE-2099-0001 %s in base image"}}]}]}\\n' \\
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
    shutil.copy2(REPO_ROOT / "ci" / "run-container-scan.sh", root / "ci" / "run-container-scan.sh")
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
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
        "STUB_LOG": str(sandbox / "trivy.log"),
    }
    env.update(extra)
    return env


def _run_wrapper(
    sandbox: Path,
    prepare_contract: bool = True,
    prepare_env: dict[str, str] | None = None,
    **env_extra: str,
) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    if prepare_env:
        env.update(prepare_env)
    if prepare_contract:
        # The real preparation writes the contract the wrapper consumes.
        contract = container_scan.prepare(
            sandbox, env, sandbox / "reports" / "container-scan.env"
        )
        env.update(contract)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "run-container-scan.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_local(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", "-m", "gates.local", "container-scan"],
        env=_gate_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "trivy.log").read_text(encoding="utf-8").splitlines()


def test_prepare_emits_the_digest_target_from_the_build_contract(
    sandbox: Path, tmp_path: Path
) -> None:
    values = container_scan.prepare(sandbox, _gate_env(sandbox), tmp_path / "scan.env")
    ignore = str(sandbox / ".trivyignore")
    cache = str(sandbox / "cache")
    target = f"{IMAGE_PATH}@{DIGEST}"
    shared = (
        f"image {target}"
        " --scanners vuln"
        f" --ignorefile {ignore}"
        f" --cache-dir {cache} --skip-db-update"
    )
    assert values == {
        "IMAGE_VERDICT_ARGS": f"{shared} --severity CRITICAL,HIGH --exit-code 1",
        "IMAGE_JSON_ARGS": f"{shared} --format json --output reports/trivy-image.json",
        "IMAGE_SARIF_ARGS": f"{shared} --format sarif --output reports/trivy-image.sarif",
    }
    contract_text = (tmp_path / "scan.env").read_text(encoding="utf-8")
    assert SECRET not in contract_text


def test_prepare_rejects_a_tag_instead_of_a_digest(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(
            sandbox, _gate_env(sandbox, IMAGE_DIGEST="staging"), tmp_path / "scan.env"
        )
    assert "staging" in str(raised.value)
    assert not (tmp_path / "scan.env").exists()


def test_prepare_fails_closed_when_no_digest_was_recorded(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(
            sandbox, _gate_env(sandbox, IMAGE_DIGEST=""), tmp_path / "scan.env"
        )
    assert "IMAGE_DIGEST" in str(raised.value)


def test_prepare_fails_closed_when_the_registry_image_path_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(
            sandbox, _gate_env(sandbox, CI_REGISTRY_IMAGE=""), tmp_path / "scan.env"
        )
    assert "CI_REGISTRY_IMAGE" in str(raised.value)


def test_prepare_fails_closed_when_the_registry_credentials_are_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(
            sandbox, _gate_env(sandbox, CI_REGISTRY_PASSWORD=""), tmp_path / "scan.env"
        )
    assert "CI_REGISTRY_PASSWORD" in str(raised.value)


def test_prepare_fails_closed_when_the_cache_holds_no_database(
    sandbox: Path, tmp_path: Path
) -> None:
    shutil.rmtree(sandbox / "cache" / "db")
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(sandbox, _gate_env(sandbox), tmp_path / "scan.env")
    assert "database" in str(raised.value)


def test_prepare_fails_closed_when_the_ignore_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / ".trivyignore").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(sandbox, _gate_env(sandbox), tmp_path / "scan.env")
    assert ".trivyignore" in str(raised.value)


def test_prepare_fails_closed_when_the_vex_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        container_scan.prepare(
            sandbox, _gate_env(sandbox, VEX_FILE="missing.json"), tmp_path / "scan.env"
        )
    assert "VEX_FILE" in str(raised.value)


def test_wrapper_scans_the_staged_digest_never_a_tag(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " | ".join(_argv_log(sandbox))
    assert f"{IMAGE_PATH}@{DIGEST}" in argv
    assert ":staging" not in argv
    assert "latest" not in argv


def test_wrapper_receives_the_credentials_through_the_documented_variables(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert "TRIVY_USERNAME set TRIVY_PASSWORD set" in _argv_log(sandbox)[0]


def test_wrapper_fails_closed_when_the_registry_credentials_are_missing(
    sandbox: Path,
) -> None:
    # The preparation validates the credentials; the wrapper only plumbs
    # them into the tool's environment per call — absent, the shell fails
    # closed before any tool runs.
    result = _run_wrapper(sandbox, prepare_contract=False, CI_REGISTRY_PASSWORD="")
    assert result.returncode != 0
    assert not (sandbox / "trivy.log").exists()


def test_wrapper_exits_0_and_writes_the_sarif_report_on_a_clean_image(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "trivy-image.sarif").is_file()


@pytest.mark.parametrize("severity", ["HIGH", "CRITICAL"])
def test_wrapper_blocks_on_a_blocking_finding_and_names_it(
    sandbox: Path, severity: str
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY=severity)
    assert result.returncode == 1
    sarif = (sandbox / "reports" / "trivy-image.sarif").read_text(encoding="utf-8")
    assert "CVE-2099-0001" in sarif


def test_wrapper_reports_a_medium_finding_without_blocking(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="MEDIUM")
    assert result.returncode == 0, result.stderr
    sarif = (sandbox / "reports" / "trivy-image.sarif").read_text(encoding="utf-8")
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
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL", STUB_NO_REPORTS="1")
    assert result.returncode != 0
    assert "reports/trivy-image.sarif" in result.stderr


def test_wrapper_does_not_block_a_vex_justified_finding(sandbox: Path) -> None:
    vex = sandbox / "vex.json"
    vex.write_text('{"vex":true}\n', encoding="utf-8")
    # VEX_FILE is the job variable: the preparation bakes the --vex pair
    # into every pass's argv, which is what the wrapper consumes.
    result = _run_wrapper(
        sandbox, prepare_env={"VEX_FILE": str(vex)}, STUB_SEVERITY="CRITICAL"
    )
    assert result.returncode == 0, result.stderr
    assert f"--vex {vex}" in " ".join(_argv_log(sandbox))


def test_wrapper_does_not_block_an_ignored_finding(sandbox: Path) -> None:
    (sandbox / ".trivyignore").write_text(
        "# not shipped in the runtime image\nCVE-2099-0001\n", encoding="utf-8"
    )
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 0, result.stderr


def test_wrapper_runs_the_verdict_pass_with_blocking_severities(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    verdict = [line for line in _argv_log(sandbox) if "--exit-code" in line]
    assert len(verdict) == 1
    assert "--scanners vuln" in verdict[0]
    assert "--severity CRITICAL,HIGH" in verdict[0]


def test_wrapper_keeps_every_severity_in_the_report_passes(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    reports = [line for line in _argv_log(sandbox) if "--exit-code" not in line]
    assert any("--format json --output reports/trivy-image.json" in line for line in reports)
    assert any("--format sarif --output reports/trivy-image.sarif" in line for line in reports)
    assert all("--severity" not in line for line in reports)


def test_wrapper_runs_only_three_passes(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_SEVERITY="CRITICAL")
    assert result.returncode == 1
    # The verdict pass, the JSON pass, the SARIF pass — nothing else runs.
    # (Each log line is preceded by the credential-presence line.)
    argv_lines = _argv_log(sandbox)
    assert sum(1 for line in argv_lines if line.startswith("image ")) == 3


def test_wrapper_never_downloads_a_database(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert "--skip-db-update" in " ".join(_argv_log(sandbox))


def test_wrapper_keeps_the_credential_out_of_arguments_output_and_artifacts(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    for path in sandbox.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8", errors="ignore")


def test_local_entry_chains_preparation_tool_and_verdict(sandbox: Path) -> None:
    result = _run_local(sandbox)
    assert result.returncode == 0, result.stderr
    contract = (sandbox / "reports" / "container-scan.env").read_text(encoding="utf-8")
    assert f"IMAGE_VERDICT_ARGS=image {IMAGE_PATH}@{DIGEST}" in contract
    assert (sandbox / "reports" / "trivy-image.sarif").is_file()


def test_local_entry_fails_on_a_blocking_sample(sandbox: Path) -> None:
    result = _run_local(sandbox, STUB_SEVERITY="HIGH")
    assert result.returncode == 1


# --- adapter wiring ----------------------------------------------------------
# A preparation reads its inputs from job variables the adapter declares; a
# variable declared on the execution job instead of the preparation silently
# drops the input from the contract (measured: the VEX justification never
# reached the scanner and the scan blocked on VEX-justified findings).


def _job_block(job: str) -> str:
    text = (REPO_ROOT / "ci" / "templates" / "secure.yml").read_text(encoding="utf-8")
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{job}:"))
    end = next(
        (
            i
            for i, line in enumerate(lines[start + 1 :], start + 1)
            if line and not line.startswith((" ", "#", "-"))
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


@pytest.mark.parametrize(
    "job,variable",
    [
        ("container-scan-prepare", "VEX_FILE:"),
        ("supply-chain-vex-prepare", "VEX_FILE:"),
        ("supply-chain-vex-prepare", "TRIVY_SARIF:"),
        ("supply-chain-sign-prepare", "VEX_FILE:"),
    ],
)
def test_adapter_declares_the_preparation_inputs_on_the_preparation_jobs(
    job: str, variable: str
) -> None:
    assert variable in _job_block(job), (
        f"{job} must declare {variable}: the preparation reads it and carries"
        " it into the contract; on the execution job it would be silently"
        " dropped"
    )
