"""The SCA gate: preparation, execution wrapper, and the local entry.

Hermetic: grype is a stub on PATH with canned reports and a controllable
verdict; the database is a fixture file. The preparation is the orchestrator:
it validates every input (the prefetched grype-db, the committed VEX input,
the blocking severities) and computes the contract the wrapper consumes; the
wrapper runs the one measured Grype invocation and maps the exit codes — no
validation or policy of its own.
"""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from gates import contracts, sca

REPO_ROOT = Path(__file__).resolve().parents[4]

_GATE_MODULES = ("__init__.py", "contracts.py", "sca.py", "local.py")

_GRYPE_STUB = """\
#!/bin/sh
# Stub scanner: records every invocation (argv and the policy environment),
# writes canned reports to the -o FORMAT=PATH outputs, and returns a
# controllable verdict (2 = a finding at or above the threshold, as measured
# on the pinned Grype; any other non-zero = a scan error).
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
printf 'SYFT_SELECT_CATALOGERS=%s GRYPE_DB_AUTO_UPDATE=%s\\n' \\
  "${SYFT_SELECT_CATALOGERS:-}" "${GRYPE_DB_AUTO_UPDATE:-}" >>"$STUB_LOG"

# The measured grype behavior the stub models (fact (e) of run-sca.sh):
# with auto-update off and no prefetched database in the cache dir, the
# scan cannot run — a scan error (exit 3), never a download.
if [ ! -s "${GRYPE_DB_CACHE_DIR:-/nonexistent}/grype-db" ]; then
  echo "grype stub: no prefetched vulnerability database in GRYPE_DB_CACHE_DIR" >&2
  exit 3
fi

if [ -z "${STUB_NO_REPORTS:-}" ]; then
  for arg in "$@"; do
    case $arg in
      json=*)
        if [ -n "${STUB_EMPTY_REPORTS:-}" ]; then
          : >"${arg#json=}"
        else
          printf '{"matches":[],"ignoredMatches":[{"vulnerability":{"id":"CVE-2099-0001"}}],"descriptor":{"name":"grype"}}\\n' \\
            >"${arg#json=}"
        fi
        ;;
      sarif=*)
        if [ -n "${STUB_EMPTY_REPORTS:-}" ]; then
          : >"${arg#sarif=}"
        else
          printf '{"version":"2.1.0","runs":[{"results":[{"ruleId":"CVE-2099-0001"}]}]}\\n' \\
            >"${arg#sarif=}"
        fi
        ;;
    esac
  done
fi

exit "${STUB_RC:-0}"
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
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-sca.sh", root / "ci" / "common" / "wrappers" / "run-sca.sh")
    cache = root / "cache"
    cache.mkdir()
    (cache / "grype-db").write_text("db\n", encoding="utf-8")
    (root / "vex.json").write_text('{"statements":[]}\n', encoding="utf-8")
    # The prefetch's transient contract (design D2): written by the grype-db
    # job, consumed here as a fixture — never committed to the repository.
    reports = root / "reports"
    reports.mkdir()
    (reports / "grype-db-ok.env").write_text("GRYPE_DB_OK=true\n", encoding="utf-8")
    grype = root / "bin" / "grype"
    grype.write_text(_GRYPE_STUB, encoding="utf-8")
    grype.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci" / "common"),
        "GRYPE_DB_CACHE_DIR": str(sandbox / "cache"),
        "VEX_FILE": str(sandbox / "vex.json"),
        "STUB_LOG": str(sandbox / "grype.log"),
    }
    env.update(extra)
    return env


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "grype.log").read_text(encoding="utf-8").splitlines()


# --- the preparation -----------------------------------------------------


def test_prepare_writes_the_contract_from_the_real_repository(tmp_path: Path) -> None:
    """The committed VEX document is the real fixture; the grype-db contract
    is transient evidence (never committed), so it is a hermetic fixture
    file beside the preparation."""
    repo = tmp_path / "repo"
    (repo / "vex").mkdir(parents=True)
    shutil.copy2(REPO_ROOT / "vex" / "openvex.json", repo / "vex" / "openvex.json")
    (repo / "reports").mkdir()
    (repo / "reports" / "grype-db-ok.env").write_text(
        "GRYPE_DB_OK=true\n", encoding="utf-8"
    )
    vex = repo / "vex" / "openvex.json"
    values = sca.prepare(
        repo,
        {
            "GRYPE_DB_CACHE_DIR": str(tmp_path / "cache"),
            "VEX_FILE": str(vex),
        },
        tmp_path / "sca.env",
    )
    assert values == {
        "SCA_ARGS": (
            "dir:."
            " --fail-on high"
            f" --vex {vex}"
            " --exclude ./.git/**"
            " --exclude ./node_modules/**"
            " --exclude ./.pnpm-store/**"
            " --exclude ./ci/cache/semgrep-cache*/**"
            " --exclude ./dist/**"
            " --exclude ./coverage/**"
            " --exclude ./reports/**"
            " --exclude ./ci/cache/grype-bin/**"
            " --exclude ./ci/cache/grypedb/**"
            " --exclude ./ci/cache/tarball-cache/**"
            " -o json=reports/grype-sca.json"
            " -o sarif=reports/grype-sca.sarif"
        ),
        "SCA_SELECT_CATALOGERS": "+javascript-package-cataloger",
    }


def test_prepare_excludes_the_jobs_own_tool_directories(sandbox: Path) -> None:
    """The measured amendment (run of 2026-12-08): the scan target `dir:.`
    includes the scratch directories the job itself creates, and the
    go-module binary cataloger reads the grype binary's linked modules —
    the gate blocked on its own scanner (GHSA-8r27-38ww high in
    ci/cache/grype-bin/grype, no fix version published). The job scratch directories
    are never repository source and are excluded from the scan scope."""
    values = sca.prepare(
        sandbox,
        {
            "GRYPE_DB_CACHE_DIR": str(sandbox / "cache"),
            "VEX_FILE": str(sandbox / "vex.json"),
        },
        sandbox / "reports" / "sca.env",
    )
    argv = values["SCA_ARGS"]
    assert "--exclude ./ci/cache/grype-bin/**" in argv
    assert "--exclude ./ci/cache/grypedb/**" in argv
    assert "--exclude ./ci/cache/tarball-cache/**" in argv


def test_prepare_passes_a_relative_vex_file_through(
    sandbox: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job sets VEX_FILE relative to the repository root; it is used as is."""
    monkeypatch.chdir(sandbox)
    values = sca.prepare(
        sandbox,
        {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": "vex.json"},
        tmp_path / "sca.env",
    )
    assert "--vex vex.json" in values["SCA_ARGS"]


def test_prepare_maps_the_shared_threshold_to_the_fail_on_flag(
    sandbox: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(sandbox)
    values = sca.prepare(
        sandbox,
        {
            "GRYPE_DB_CACHE_DIR": str(sandbox / "cache"),
            "VEX_FILE": "vex.json",
            "SCAN_BLOCKING_SEVERITY": "CRITICAL",
        },
        tmp_path / "sca.env",
    )
    assert "--fail-on critical" in values["SCA_ARGS"]
    values = sca.prepare(
        sandbox,
        {
            "GRYPE_DB_CACHE_DIR": str(sandbox / "cache"),
            "VEX_FILE": "vex.json",
            "SCAN_BLOCKING_SEVERITY": "HIGH,CRITICAL",
        },
        tmp_path / "sca.env",
    )
    assert "--fail-on high" in values["SCA_ARGS"]


def test_prepare_carries_no_ignore_file_reference(
    sandbox: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No .trivyignore is read anywhere: the committed VEX is the only input."""
    monkeypatch.chdir(sandbox)
    (sandbox / ".trivyignore").write_text("CVE-2099-0001\n", encoding="utf-8")
    values = sca.prepare(
        sandbox,
        {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": "vex.json"},
        tmp_path / "sca.env",
    )
    argv = " | ".join(values.values())
    assert "--ignorefile" not in argv
    assert ".trivyignore" not in argv
    assert ".trivyignore" not in Path(sca.__file__).read_text(encoding="utf-8")


def test_prepare_fails_closed_when_vex_file_is_absent(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox, {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache")}, tmp_path / "sca.env"
        )
    assert "VEX_FILE" in str(raised.value)
    assert "is not set" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


@pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root reads mode-000 files: an unreadable file is not producible"
    " as root, and CI jobs run as root",
)
def test_prepare_fails_closed_when_vex_file_is_unreadable(
    sandbox: Path, tmp_path: Path
) -> None:
    vex = sandbox / "vex.json"
    vex.chmod(0)
    try:
        with pytest.raises(contracts.ContractError) as raised:
            sca.prepare(
                sandbox,
                {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": str(vex)},
                tmp_path / "sca.env",
            )
    finally:
        vex.chmod(stat.S_IRUSR | stat.S_IWUSR)
    # The shared helper's message (`gates.contracts.require_vex_file`) —
    # identical in every consuming module.
    assert "does not exist or is unreadable" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


def test_prepare_fails_closed_when_vex_file_is_not_a_regular_file(
    sandbox: Path, tmp_path: Path
) -> None:
    """A path that exists but is not a readable regular file fails closed
    under any uid (the portable half of the unreadable case)."""
    vex = sandbox / "vex.json"
    vex.unlink()
    vex.mkdir()
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox,
            {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": str(vex)},
            tmp_path / "sca.env",
        )
    # The shared helper's message (`gates.contracts.require_vex_file`).
    assert "does not exist or is unreadable" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


def test_prepare_fails_closed_when_the_cache_is_not_set(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(sandbox, {"VEX_FILE": "vex.json"}, tmp_path / "sca.env")
    assert "GRYPE_DB_CACHE_DIR" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


def test_prepare_fails_closed_when_the_grype_db_contract_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    """The prefetch's contract is the preparation's input (design D2): the
    preparation validates it fail-closed, naming the missing contract,
    before any tool runs — it never restores the database bytes itself."""
    (sandbox / "reports" / "grype-db-ok.env").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox,
            {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": "vex.json"},
            tmp_path / "sca.env",
        )
    assert "grype-db-ok.env" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


def test_prepare_fails_closed_when_the_grype_db_contract_is_malformed(
    sandbox: Path, tmp_path: Path
) -> None:
    """A contract that does not attest the verified database is not one:
    an empty, wrong-valued or multi-line file fails the preparation closed,
    naming the contract."""
    (sandbox / "reports" / "grype-db-ok.env").write_text(
        "GRYPE_DB_OK=false\n", encoding="utf-8"
    )
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox,
            {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": "vex.json"},
            tmp_path / "sca.env",
        )
    assert "grype-db-ok.env" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


def test_prepare_trusts_the_contract_not_the_database_bytes(
    sandbox: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The contract attests the verified database; the database bytes are
    the execution job's consumption, not the preparation's check. An empty
    cache directory does not fail the preparation."""
    monkeypatch.chdir(sandbox)
    shutil.rmtree(sandbox / "cache")
    (sandbox / "cache").mkdir()
    values = sca.prepare(
        sandbox,
        {"GRYPE_DB_CACHE_DIR": str(sandbox / "cache"), "VEX_FILE": "vex.json"},
        tmp_path / "sca.env",
    )
    assert "SCA_ARGS" in values


@pytest.mark.parametrize("value", ["CRITICAL,EXTREME", "UNKNOWN", " , ,", "critical"])
def test_prepare_fails_closed_on_a_malformed_blocking_severity(
    sandbox: Path, tmp_path: Path, value: str
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sca.prepare(
            sandbox,
            {
                "GRYPE_DB_CACHE_DIR": str(sandbox / "cache"),
                "VEX_FILE": "vex.json",
                "SCAN_BLOCKING_SEVERITY": value,
            },
            tmp_path / "sca.env",
        )
    assert "SCAN_BLOCKING_SEVERITY" in str(raised.value)
    assert not (tmp_path / "sca.env").exists()


# --- the execution wrapper ------------------------------------------------


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox, **env_extra)
    # The real preparation writes the contract the wrapper consumes.
    contract = sca.prepare(sandbox, env, sandbox / "reports" / "sca.env")
    env.update(contract)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sca.sh")],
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


def test_wrapper_exits_0_and_writes_both_reports_on_a_clean_scan(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "grype-sca.sarif").is_file()
    assert (sandbox / "reports" / "grype-sca.json").is_file()


def test_wrapper_runs_one_invocation_with_the_computed_argv(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv_log = [line for line in _argv_log(sandbox) if not line.startswith(("SYFT_", "GRYPE_"))]
    assert len(argv_log) == 1
    argv = argv_log[0]
    assert "dir:." in argv
    assert "--fail-on high" in argv
    assert f"--vex {sandbox / 'vex.json'}" in argv
    assert "--exclude ./node_modules/**" in argv
    assert "-o json=reports/grype-sca.json" in argv
    assert "-o sarif=reports/grype-sca.sarif" in argv


def test_wrapper_disables_the_database_auto_update_and_sets_the_cataloger(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    env_log = _argv_log(sandbox)[1]
    assert "SYFT_SELECT_CATALOGERS=+javascript-package-cataloger" in env_log
    assert "GRYPE_DB_AUTO_UPDATE=false" in env_log


def test_wrapper_blocks_on_a_blocking_finding_and_names_the_report(
    sandbox: Path,
) -> None:
    """The bad sample: a HIGH/CRITICAL match no VEX statement justifies."""
    result = _run_wrapper(sandbox, STUB_RC="2")
    assert result.returncode == 1
    assert "blocking" in result.stderr
    assert "reports/grype-sca.sarif" in result.stderr
    sarif = (sandbox / "reports" / "grype-sca.sarif").read_text(encoding="utf-8")
    assert "CVE-2099-0001" in sarif
    # Both reports are written on the failing run (the evidence survives it).
    assert (sandbox / "reports" / "grype-sca.sarif").stat().st_size > 0
    assert (sandbox / "reports" / "grype-sca.json").stat().st_size > 0


def test_wrapper_passes_a_vex_suppressed_finding_recorded_as_non_blocking(
    sandbox: Path,
) -> None:
    """The same finding with a VEX statement passes; the report keeps it as
    non-blocking (measured fact (b): it moves to ignored_matches)."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    report = json.loads(
        (sandbox / "reports" / "grype-sca.json").read_text(encoding="utf-8")
    )
    assert report["matches"] == []
    assert report["ignoredMatches"][0]["vulnerability"]["id"] == "CVE-2099-0001"


def test_wrapper_reports_a_below_threshold_finding_without_blocking(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    sarif = (sandbox / "reports" / "grype-sca.sarif").read_text(encoding="utf-8")
    assert "CVE-2099-0001" in sarif


def test_wrapper_blocks_as_a_scan_error_on_an_unexpected_exit_code(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_RC="3")
    assert result.returncode == 3
    assert "scan error" in result.stderr


def test_wrapper_fails_closed_when_a_blocking_run_left_no_sarif(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_RC="2", STUB_NO_REPORTS="1")
    assert result.returncode != 0
    assert "reports/grype-sca.sarif" in result.stderr


def test_wrapper_fails_closed_when_a_blocking_run_left_an_empty_sarif(
    sandbox: Path,
) -> None:
    """A failed scan can leave a zero-byte report behind (measured, (d))."""
    result = _run_wrapper(sandbox, STUB_RC="2", STUB_EMPTY_REPORTS="1")
    assert result.returncode != 0
    assert "reports/grype-sca.sarif" in result.stderr


def test_wrapper_fails_closed_when_a_contract_lies_about_the_database(
    sandbox: Path,
) -> None:
    """The deliberately bad sample: the contract exists (the prefetch wrote
    it) but the cache carries no database. A stale or forged contract only
    delays detection — the execution pass fails closed as a scan error."""
    shutil.rmtree(sandbox / "cache")
    (sandbox / "cache").mkdir()
    env = _gate_env(sandbox)
    contract = sca.prepare(sandbox, env, sandbox / "reports" / "sca.env")
    env.update(contract)
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sca.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "scan error" in result.stderr


def test_wrapper_passes_no_registry_credentials(sandbox: Path) -> None:
    """The pass scans the checkout; the registry is never a scan input."""
    result = _run_wrapper(
        sandbox,
        CI_REGISTRY_USER="stub-user",
        CI_REGISTRY_PASSWORD="stub-password",
    )
    assert result.returncode == 0, result.stderr
    argv = " | ".join(_argv_log(sandbox))
    assert "stub-user" not in argv
    assert "stub-password" not in argv
    assert "registry" not in argv


# --- the local entry ------------------------------------------------------


def test_local_entry_chains_preparation_tool_and_verdict(sandbox: Path) -> None:
    result = _run_local(sandbox)
    assert result.returncode == 0, result.stderr
    contract = (sandbox / "reports" / "sca.env").read_text(encoding="utf-8")
    assert "SCA_ARGS=" in contract
    assert "--fail-on high" in contract
    assert (sandbox / "reports" / "grype-sca.sarif").is_file()


def test_local_entry_fails_on_a_blocking_sample(sandbox: Path) -> None:
    result = _run_local(sandbox, STUB_RC="2")
    assert result.returncode == 1
