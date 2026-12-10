"""The transient-artifact prune: the caller's prune-transients job and its
wrapper `.github/scripts/run-prune-transients.sh`.

The job runs once both workflow units complete — whatever their
conclusion — and deletes exactly the run's artifacts whose names the
committed classification (`ci/common/transient-artifacts.list`) calls transient:
the handoffs have crossed their job boundaries, so the heavy database
transport's residency is the run's length instead of the one-day floor.
The wrapper is exercised with a stubbed `gh` on PATH — no network, no
real deletion — so the fail-closed guards and the exact deletion set are
provable offline. A failed prune is visible on the job's step and never
alters the run's conclusion (the prune is storage hygiene, never a gate).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
CALLER = REPO_ROOT / ".github" / "workflows" / "ci.yml"
PRUNE_WRAPPER = REPO_ROOT / ".github" / "scripts" / "run-prune-transients.sh"
CLASSIFICATION = REPO_ROOT / "ci/common/transient-artifacts.list"

RUN_ID = "1234567890"
API_BASE = "https://api.github.test"
REPOSITORY = "owner/project"
TOKEN = "stub-token-abc123"

# The listing the stub serves: the run's transients beside its evidence.
# The expected deletion set is computed against the committed
# classification, so a reclassified identity moves the expectation.
LISTING = (
    "201 secrets-contract\n"
    "202 kingfisher-sarif\n"
    "203 grype-db\n"
    "204 cosign-pub\n"
    "205 cbom-merged\n"
    "206 pushed-image-contract\n"
    "207 vex-contract\n"
)

_GH_STUB = """\
#!/bin/sh
# Stub gh: records every invocation, serves the fixture listing for the
# run-artifacts call, and records every deletion by artifact id.
: "${GH_STUB_LOG:?GH_STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$GH_STUB_LOG"
for a in "$@"; do
  case $a in
    */actions/runs/*artifacts*)
      [ -n "${GH_STUB_LISTING:-}" ] && cat "$GH_STUB_LISTING"
      exit "${GH_STUB_LIST_RC:-0}"
      ;;
    */actions/artifacts/*)
      id=${a##*/}
      printf '%s\\n' "$id" >>"${GH_STUB_DELETE_LOG:?GH_STUB_DELETE_LOG must be set}"
      exit "${GH_STUB_DELETE_RC:-0}"
      ;;
  esac
done
echo "gh stub: unexpected invocation: $*" >&2
exit 1
"""


# --- the caller's job --------------------------------------------------------


def _caller() -> dict:
    return yaml.safe_load(CALLER.read_text(encoding="utf-8"))


def _prune_job() -> dict:
    return (_caller().get("jobs") or {})["prune-transients"]


def test_the_prune_job_needs_both_units_and_runs_on_success() -> None:
    """Placement: the prune waits for both clusters and fires on a green
    conclusion only — on a failed run the handoffs stay (bounded by the
    one-day retention) so a partial re-run of that run still finds its
    producers' artifacts."""
    job = _prune_job()
    assert sorted(job.get("needs") or []) == ["analysis", "supply-chain"]
    assert job.get("if") == "success()"


def test_the_prune_job_grants_only_the_artifact_management_scope() -> None:
    """The token is exactly contents: read + actions: write at job level
    — the artifact-management scope, nothing beside it."""
    assert _prune_job().get("permissions") == {
        "contents": "read",
        "actions": "write",
    }


def test_the_prune_step_never_alterts_the_runs_conclusion() -> None:
    """A failed prune must never fail the run (the fork's read-only
    token cannot delete; the one-day retention remains the bound): the
    wrapper's step carries continue-on-error."""
    steps = [
        step
        for step in _prune_job().get("steps") or []
        if "run" in step and "uses" not in step
    ]
    assert len(steps) == 1, "the prune runs the wrapper in a single step"
    assert ".github/scripts/run-prune-transients.sh" in steps[0]["run"]
    assert steps[0].get("continue-on-error") is True


def test_the_prune_job_addresses_this_run_through_the_committed_list() -> None:
    env = _prune_job().get("env") or {}
    assert env.get("TRANSIENT_ARTIFACTS_LIST") == "ci/common/transient-artifacts.list"
    assert env.get("WORKFLOW_RUN_ID") == "${{ github.run_id }}"
    assert env.get("GH_TOKEN") == "${{ github.token }}"


def test_the_prune_job_references_no_repository_secret() -> None:
    text = CALLER.read_text(encoding="utf-8")
    assert "${{ secrets." not in text
    assert "${{ github.token }}" in text


# --- the wrapper -----------------------------------------------------------------


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / ".github" / "scripts").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(
        PRUNE_WRAPPER, root / ".github" / "scripts" / "run-prune-transients.sh"
    )
    gh = root / "bin" / "gh"
    gh.write_text(_GH_STUB, encoding="utf-8")
    gh.chmod(0o755)
    listing = root / "listing"
    listing.write_text(LISTING, encoding="utf-8")
    return root


def _guard_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "WORKFLOW_RUN_ID": RUN_ID,
        "GITHUB_API_URL": API_BASE,
        "GITHUB_REPOSITORY": REPOSITORY,
        "GH_TOKEN": TOKEN,
        "TRANSIENT_ARTIFACTS_LIST": str(CLASSIFICATION),
        "GH_STUB_LOG": str(sandbox / "gh.log"),
        "GH_STUB_DELETE_LOG": str(sandbox / "deleted.log"),
        "GH_STUB_LISTING": str(sandbox / "listing"),
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(sandbox / ".github" / "scripts" / "run-prune-transients.sh")],
        env=_guard_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _deleted(sandbox: Path) -> list[str]:
    log = sandbox / "deleted.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _transient_names() -> set[str]:
    """The committed transient identities' GitHub upload names (the first
    column of every `transient` line; `-` names no upload)."""
    names = set()
    for line in CLASSIFICATION.read_text(encoding="utf-8").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        github_name, _gitlab_job, artifact_class = line.split()
        if artifact_class == "transient" and github_name != "-":
            names.add(github_name)
    return names


@pytest.mark.parametrize(
    "variable",
    [
        "WORKFLOW_RUN_ID",
        "GITHUB_API_URL",
        "GITHUB_REPOSITORY",
        "GH_TOKEN",
        "TRANSIENT_ARTIFACTS_LIST",
    ],
)
def test_wrapper_fails_closed_on_a_missing_input_naming_it(
    sandbox: Path, variable: str
) -> None:
    env = _guard_env(sandbox)
    del env[variable]
    result = subprocess.run(
        [str(sandbox / ".github" / "scripts" / "run-prune-transients.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "gh.log").exists()


def test_wrapper_fails_closed_when_the_classification_file_is_missing(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, TRANSIENT_ARTIFACTS_LIST=str(sandbox / "absent.list"))
    assert result.returncode != 0
    assert "TRANSIENT_ARTIFACTS_LIST" in result.stderr
    assert "absent.list" in result.stderr
    assert not (sandbox / "gh.log").exists()


def test_wrapper_fails_closed_without_the_gh_client(sandbox: Path) -> None:
    env = _guard_env(sandbox)
    # Hermetic: a PATH with no client at all — a scratch directory, never
    # the host's /usr/bin:/bin, where a developer's installed gh would
    # defeat the sample's premise.
    empty = sandbox / "no-client-bin"
    empty.mkdir()
    env["PATH"] = str(empty)
    result = subprocess.run(
        [str(sandbox / ".github" / "scripts" / "run-prune-transients.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "gh" in result.stderr
    assert not (sandbox / "gh.log").exists()


def test_wrapper_deletes_exactly_the_listed_transient_names(
    sandbox: Path,
) -> None:
    """The happy path, hermetically: the listing returns the run's
    transients beside its evidence, and the wrapper deletes exactly the
    names the committed classification calls transient — every listed
    evidence artifact is left untouched."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    transient = _transient_names()
    expected = {
        line.split()[0]
        for line in LISTING.splitlines()
        if line.split()[1] in transient
    }
    assert set(_deleted(sandbox)) == expected, (
        f"deleted {_deleted(sandbox)}, expected {sorted(expected)}"
    )
    evidence = {
        line.split()[0]
        for line in LISTING.splitlines()
        if line.split()[1] not in transient
    }
    assert not (evidence & set(_deleted(sandbox))), _deleted(sandbox)


def test_wrapper_addresses_only_this_run(sandbox: Path) -> None:
    """The listing is the run-scoped endpoint addressed by the run id: no
    artifact of any other run is ever listed or deleted."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    listing_calls = [
        line
        for line in (sandbox / "gh.log").read_text(encoding="utf-8").splitlines()
        if "/actions/runs/" in line
    ]
    assert len(listing_calls) == 1, listing_calls
    assert f"/actions/runs/{RUN_ID}/artifacts" in listing_calls[0]


def test_wrapper_lets_the_token_through_the_environment_only(
    sandbox: Path,
) -> None:
    """The token reaches the client through `GH_TOKEN` in the environment:
    it appears in no argument, no URL, and no logged invocation."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    log = (sandbox / "gh.log").read_text(encoding="utf-8")
    assert TOKEN not in log
    assert TOKEN not in result.stdout + result.stderr


def test_wrapper_fails_closed_when_the_listing_fails(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, GH_STUB_LIST_RC="1")
    assert result.returncode != 0
    assert "listing" in result.stderr
    assert _deleted(sandbox) == []


def test_wrapper_fails_closed_when_a_deletion_fails(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, GH_STUB_DELETE_RC="1")
    assert result.returncode != 0
    assert "deleting" in result.stderr
