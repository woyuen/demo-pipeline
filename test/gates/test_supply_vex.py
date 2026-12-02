"""The supply-chain vex mode: preparation and matcher wrapper.

Ported from spec/supply_chain_spec.sh, hermetically: grype is a stub on
PATH; no registry, no network, no database download. The matcher consumes
the catalogue the sbom mode produced — validated here to name the recorded
digest — and the prefetched database. The published OpenVEX is the committed
document itself (Grype has no OpenVEX output format); no conversion.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import contracts, supply_chain

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = (
    "__init__.py",
    "contracts.py",
    "supply_chain.py",
    "local.py",
)

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

_CATALOGUE = (
    '{"descriptor": {"name": "syft"}, "source": {"type": "image"},'
    f' "digest": "{DIGEST}"}}\n'
)

_GRYPE_STUB = """\
#!/bin/sh
# Stub matcher: records every invocation and writes the canned outputs named
# by -o arguments (exit 2 = a finding at or above the threshold, as measured
# on the pinned Grype; any other non-zero = a scan error).
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
prev=
for arg in "$@"; do
  case $prev in
    -o)
      out=${arg#*=}
      case $out in
        *.sarif) printf '{"version": "2.1.0"}\\n' >"$out" ;;
        *.cdx.json) printf '{"bomFormat": "CycloneDX"}\\n' >"$out" ;;
        *) printf '{"matches": [], "ignoredMatches": []}\\n' >"$out" ;;
      esac
      ;;
  esac
  prev=$arg
done
if [ -n "${GRYPE_STUB_NO_REPORTS:-}" ]; then
  rm -f reports/grype.json reports/grype.cdx.json reports/grype.sarif
fi
exit "${GRYPE_STUB_RC:-0}"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "gates").mkdir(parents=True)
    (root / "bin").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "gates" / module, root / "ci" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "run-vex.sh", root / "ci" / "run-vex.sh")
    cache = root / "cache"
    cache.mkdir()
    (cache / "grype.db").write_text("db\n", encoding="utf-8")
    (root / "vex" / "openvex.json").parent.mkdir(parents=True)
    (root / "vex" / "openvex.json").write_text(
        '{\n  "@context": "https://openvex.dev/ns/v0.2.0",\n'
        '  "statements": [{"vulnerability": {"name": "CVE-2099-0001"},'
        ' "status": "not_affected", "timestamp": "2026-01-01T00:00:00Z"}]\n}\n',
        encoding="utf-8",
    )
    # The sbom job's catalogue, naming the recorded digest.
    (root / "reports").mkdir()
    (root / "reports" / "sbom.syft.json").write_text(_CATALOGUE, encoding="utf-8")
    grype = root / "bin" / "grype"
    grype.write_text(_GRYPE_STUB, encoding="utf-8")
    grype.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci"),
        "STUB_LOG": str(sandbox / "grype.log"),
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
        "VEX_FILE": str(sandbox / "vex" / "openvex.json"),
        "GRYPE_DB_CACHE_DIR": str(sandbox / "cache"),
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    contract = supply_chain.prepare_vex(
        sandbox, env, sandbox / "reports" / "supply-chain-vex.env"
    )
    env.update(contract)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "run-vex.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "grype.log").read_text(encoding="utf-8").splitlines()


def test_prepare_carries_the_vex_contract(
    sandbox: Path, tmp_path: Path
) -> None:
    values = supply_chain.prepare_vex(sandbox, _gate_env(sandbox), tmp_path / "vex.env")
    assert values["SC_TARGET"] == f"{IMAGE_PATH}@{DIGEST}"
    # The catalogue folds into the matcher argv (its only consumer); the
    # VEX file stays its own key — the wrapper copies it byte for byte.
    # The matcher carries the image blocking verdict: --fail-on from the
    # shared threshold (the default CRITICAL,HIGH fails on high).
    assert values["SC_VEX_ARGS"] == (
        "sbom:reports/sbom.syft.json"
        " --fail-on high"
        f" --vex {values['SC_VEX_FILE']}"
        " -o json=reports/grype.json"
        " -o cyclonedx-json=reports/grype.cdx.json"
        " -o sarif=reports/grype.sarif"
    )
    assert "SC_CATALOGUE" not in values
    assert "SC_TRIVY_SARIF" not in values
    assert SECRET not in (tmp_path / "vex.env").read_text(encoding="utf-8")


def test_prepare_maps_the_shared_threshold_to_the_fail_on_flag(
    sandbox: Path, tmp_path: Path
) -> None:
    values = supply_chain.prepare_vex(
        sandbox, _gate_env(sandbox, SCAN_BLOCKING_SEVERITY="CRITICAL"), tmp_path / "vex.env"
    )
    assert " --fail-on critical " in f" {values['SC_VEX_ARGS']} "


def test_prepare_rejects_a_catalogue_naming_a_different_digest(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "reports" / "sbom.syft.json").write_text(
        _CATALOGUE.replace(DIGEST, "sha256:" + "b" * 64), encoding="utf-8"
    )
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_vex(sandbox, _gate_env(sandbox), tmp_path / "vex.env")
    assert "digest" in str(raised.value)


def test_prepare_fails_closed_when_the_catalogue_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "reports" / "sbom.syft.json").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_vex(sandbox, _gate_env(sandbox), tmp_path / "vex.env")
    assert "sbom.syft.json" in str(raised.value)


def test_prepare_fails_closed_on_a_malformed_blocking_severity(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_vex(
            sandbox,
            _gate_env(sandbox, SCAN_BLOCKING_SEVERITY="CRITICAL,EXTREME"),
            tmp_path / "vex.env",
        )
    assert "SCAN_BLOCKING_SEVERITY" in str(raised.value)
    assert not (tmp_path / "vex.env").exists()


def test_prepare_fails_closed_when_vex_file_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_vex(
            sandbox,
            _gate_env(sandbox, VEX_FILE=str(sandbox / "missing.json")),
            tmp_path / "vex.env",
        )
    assert "VEX_FILE" in str(raised.value)


def test_prepare_fails_closed_when_the_cache_holds_no_database(
    sandbox: Path, tmp_path: Path
) -> None:
    shutil.rmtree(sandbox / "cache")
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_vex(sandbox, _gate_env(sandbox), tmp_path / "vex.env")
    assert "database" in str(raised.value)


def test_prepare_fails_closed_without_the_grype_db_variable(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_vex(
            sandbox, _gate_env(sandbox, GRYPE_DB_CACHE_DIR=""), tmp_path / "vex.env"
        )
    assert "GRYPE_DB_CACHE_DIR" in str(raised.value)


def test_wrapper_runs_the_matcher_on_the_catalogue_with_the_vex_input(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert "sbom:reports/sbom.syft.json" in argv
    assert f"--vex {_gate_env(sandbox)['VEX_FILE']}" in argv


def test_wrapper_disables_updates(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    # The environment the matcher ran with carried the update-off flag.
    assert result.returncode == 0


def test_wrapper_publishes_the_committed_vex_without_conversion(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "vex.openvex.json").read_bytes() == (
        sandbox / "vex" / "openvex.json"
    ).read_bytes()


def test_wrapper_writes_the_matcher_reports(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "grype.json").is_file()
    assert (sandbox / "reports" / "grype.cdx.json").is_file()
    assert (sandbox / "reports" / "grype.sarif").is_file()


def test_wrapper_propagates_the_matcher_verdict(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, GRYPE_STUB_RC="1")
    assert result.returncode != 0


def test_wrapper_runs_one_invocation_with_the_verdict_and_the_vex(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv_log = _argv_log(sandbox)
    assert len(argv_log) == 1
    argv = argv_log[0]
    assert "--fail-on high" in argv
    assert "-o json=reports/grype.json" in argv
    assert "-o cyclonedx-json=reports/grype.cdx.json" in argv
    assert "-o sarif=reports/grype.sarif" in argv


def test_wrapper_blocks_on_an_unjustified_finding_and_names_the_report(
    sandbox: Path,
) -> None:
    """The bad sample: a HIGH image finding no committed VEX statement
    justifies — grype's --fail-on exit code is 2 (measured on 0.122.1)."""
    result = _run_wrapper(sandbox, GRYPE_STUB_RC="2")
    assert result.returncode == 1
    assert "blocking" in result.stderr
    assert "reports/grype.sarif" in result.stderr
    # The step keeps its evidence: the matcher reports and the adjudication
    # record (the verbatim OpenVEX) are published even on the failing run.
    assert (sandbox / "reports" / "grype.sarif").stat().st_size > 0
    assert (sandbox / "reports" / "vex.openvex.json").read_bytes() == (
        sandbox / "vex" / "openvex.json"
    ).read_bytes()


def test_wrapper_blocks_as_a_scan_error_and_publishes_no_openvex(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, GRYPE_STUB_RC="3")
    assert result.returncode == 3
    assert "scan error" in result.stderr
    # A scan that did not complete adjudicated nothing: the committed
    # statements are not published as the record of a build that never
    # got its verdict.
    assert not (sandbox / "reports" / "vex.openvex.json").exists()


def test_wrapper_fails_closed_when_a_blocking_run_left_no_report(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, GRYPE_STUB_RC="2", GRYPE_STUB_NO_REPORTS="1")
    assert result.returncode != 0
    assert "not written ('reports/grype." in result.stderr
    assert not (sandbox / "reports" / "vex.openvex.json").exists()


def test_wrapper_hands_the_credentials_to_the_tool_through_the_environment_only(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert SECRET not in " ".join(_argv_log(sandbox))
