"""The adapter governance gate (design D2 of harden-pipeline-isolation):
the only action references and token grants the GitHub adapter executes
are the committed ones, checked against two committed data files — the
action allowlist and the per-job grants map.

Hermetic: the fixtures are written into the test's temporary directory,
the gate's paths are pointed at them through the same environment
overrides the gate itself honors (the check_digests pattern), and no
network, platform, or repository state is touched. Deliberately
non-conforming samples fail the same main() that judges the committed
files, naming the offender.
"""

import os
from pathlib import Path

import pytest

from gates import adapter_governance

CHECKOUT_SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
CACHE_SHA = "55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
EVIL_SHA = "a" * 64


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _conforming_workflow(name: str, job: str, scopes: str) -> str:
    """A minimal workflow in the committed shape: empty workflow-level
    permissions, one job declaring its exact grant, allowlisted steps."""
    return f"""\
name: {name}
on: push
permissions: {{}}
jobs:
  {job}:
    runs-on: ubuntu-24.04
    permissions:
      {scopes}
    steps:
      - uses: actions/checkout@{CHECKOUT_SHA}
        with:
          persist-credentials: false
      - uses: actions/cache@{CACHE_SHA}
        with:
          path: ci/cache/tarball-cache
"""


def _conforming_set(tmp_path: Path) -> tuple[Path, Path, list[Path]]:
    """The allowlist and grants data files, plus a two-file conforming
    workflow set: a read-only job and a registry writer."""
    allowlist = _write(
        tmp_path / "action-allowlist.list",
        f"actions/checkout@{CHECKOUT_SHA}\n"
        f"actions/cache@{CACHE_SHA}\n"
        "./.github/actions/*\n",
    )
    grants = _write(
        tmp_path / "job-grants.map",
        "lint = contents:read\n"
        "docker-build = contents:read,packages:write\n",
    )
    files = [
        _write(
            tmp_path / "analysis.yml",
            _conforming_workflow("analysis", "lint", "contents: read"),
        ),
        _write(
            tmp_path / "ci.yml",
            _conforming_workflow(
                "ci", "docker-build", "contents: read\n      packages: write"
            ),
        ),
    ]
    return allowlist, grants, files


def _set_paths(
    monkeypatch: pytest.MonkeyPatch, files: list[Path], allowlist: Path, grants: Path
) -> None:
    """Point the gate's environment overrides at the fixture set."""
    monkeypatch.setenv("GOVERNANCE_WORKFLOW_FILES", os.pathsep.join(str(p) for p in files))
    monkeypatch.setenv("GOVERNANCE_ALLOWLIST_FILE", str(allowlist))
    monkeypatch.setenv("GOVERNANCE_GRANTS_FILE", str(grants))


def _run(monkeypatch: pytest.MonkeyPatch, files: list[Path], allowlist: Path, grants: Path) -> int:
    """The gate's verdict code for a fixture set."""
    _set_paths(monkeypatch, files, allowlist, grants)
    return adapter_governance.main()


def _run_capturing(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    files: list[Path],
    allowlist: Path,
    grants: Path,
) -> tuple[int, str]:
    """The gate's verdict and its stderr for a fixture set."""
    _set_paths(monkeypatch, files, allowlist, grants)
    code = adapter_governance.main()
    return code, capsys.readouterr().err


def test_a_conforming_set_passes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    allowlist, grants, files = _conforming_set(tmp_path)
    assert _run(monkeypatch, files, allowlist, grants) == 0


def test_an_unlisted_action_fails_even_when_pinned_by_a_full_sha(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Pinned is not authorized: a full-commit-SHA pin of an action outside
    the allowlist fails, naming the file and the reference."""
    allowlist, grants, files = _conforming_set(tmp_path)
    bad = _write(
        tmp_path / "bad.yml",
        _conforming_workflow("bad", "lint", "contents: read").replace(
            f"      - uses: actions/cache@{CACHE_SHA}",
            f"      - uses: evil/action@{EVIL_SHA}",
        ),
    )
    code, stderr = _run_capturing(monkeypatch, capsys, [*files, bad], allowlist, grants)
    assert code == 1
    assert "bad.yml" in stderr
    assert f"evil/action@{EVIL_SHA}" in stderr


def test_an_unpinned_allowlisted_action_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The pin is the integrity: a listed action referenced by something
    other than its pinned commit fails the gate too."""
    allowlist, grants, files = _conforming_set(tmp_path)
    bad = _write(
        tmp_path / "bad.yml",
        _conforming_workflow("bad", "lint", "contents: read").replace(
            f"actions/checkout@{CHECKOUT_SHA}", "actions/checkout@v7"
        ),
    )
    code, stderr = _run_capturing(monkeypatch, capsys, [*files, bad], allowlist, grants)
    assert code == 1
    assert "actions/checkout@v7" in stderr


def test_a_job_without_a_permissions_block_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An added job starts from a zero-scope token, never an inherited
    default: no permissions block fails the gate, naming the job."""
    allowlist, grants, files = _conforming_set(tmp_path)
    text = _conforming_workflow("bad", "lint", "contents: read")
    stripped = "\n".join(
        line for line in text.splitlines() if "contents: read" not in line
    )
    bad = _write(tmp_path / "bad.yml", stripped + "\n")
    code, stderr = _run_capturing(monkeypatch, capsys, [*files, bad], allowlist, grants)
    assert code == 1
    assert "'lint'" in stderr
    assert "no permissions block" in stderr


def test_a_scope_outside_the_map_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A grant the committed map does not name for the job fails, naming
    the job and the scope."""
    allowlist, grants, files = _conforming_set(tmp_path)
    bad = _write(
        tmp_path / "bad.yml",
        _conforming_workflow(
            "bad", "lint", "contents: read\n      issues: write"
        ),
    )
    code, stderr = _run_capturing(monkeypatch, capsys, [*files, bad], allowlist, grants)
    assert code == 1
    assert "'lint'" in stderr
    assert "issues: write" in stderr


def test_a_non_empty_workflow_level_default_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Nothing is inherited: a workflow-level default other than the empty
    map fails, naming the file and the default."""
    allowlist, grants, files = _conforming_set(tmp_path)
    bad = _write(
        tmp_path / "bad.yml",
        _conforming_workflow("bad", "lint", "contents: read").replace(
            "permissions: {}", "permissions:\n  contents: read"
        ),
    )
    code, stderr = _run_capturing(monkeypatch, capsys, [*files, bad], allowlist, grants)
    assert code == 1
    assert "bad.yml" in stderr
    assert "contents" in stderr


def test_a_grants_entry_no_workflow_declares_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The map is the single source and stays in sync with the workflows:
    a stale entry — a job no workflow file declares — fails the gate."""
    allowlist, grants, files = _conforming_set(tmp_path)
    stale = _write(
        tmp_path / "job-grants-stale.map",
        grants.read_text(encoding="utf-8") + "retired-job = contents:read\n",
    )
    code, stderr = _run_capturing(monkeypatch, capsys, files, allowlist, stale)
    assert code == 1
    assert "retired-job" in stderr


def test_a_missing_data_file_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing committed data file is an error, never a pass: the gate
    names the missing file."""
    allowlist, grants, files = _conforming_set(tmp_path)
    grants.unlink()
    code, stderr = _run_capturing(monkeypatch, capsys, files, allowlist, grants)
    assert code == 1
    assert "job-grants.map" in stderr


def test_a_malformed_grants_entry_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A grants line without the `job = scopes` shape fails closed, naming
    the line — silent data corruption is never a pass."""
    allowlist, grants, files = _conforming_set(tmp_path)
    malformed = _write(
        tmp_path / "job-grants-malformed.map",
        grants.read_text(encoding="utf-8") + "lint contents:read\n",
    )
    code, stderr = _run_capturing(monkeypatch, capsys, files, allowlist, malformed)
    assert code == 1
    assert "lint contents:read" in stderr


def test_a_local_action_reference_outside_the_composite_home_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The local-composite glob is the only local path allowed: a local
    reference pointing elsewhere fails, naming the reference."""
    allowlist, grants, files = _conforming_set(tmp_path)
    bad = _write(
        tmp_path / "bad.yml",
        _conforming_workflow("bad", "lint", "contents: read").replace(
            f"      - uses: actions/cache@{CACHE_SHA}",
            "      - uses: ./somewhere/else/action",
        ),
    )
    code, stderr = _run_capturing(monkeypatch, capsys, [*files, bad], allowlist, grants)
    assert code == 1
    assert "./somewhere/else/action" in stderr


def test_the_committed_workflows_pass_the_gate() -> None:
    """The real-tree assertion (design D2): the committed workflow files
    themselves conform — every action is an allowlist entry at its pinned
    identity, the workflow-level defaults are the empty map, and every job
    declares exactly its grants-map entry. Default paths, no overrides."""
    assert adapter_governance.main() == 0
