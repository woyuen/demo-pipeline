"""The GitHub cleanup wiring (prune-transient-artifacts, design D3): the
hermetic suite over `.github/workflows/cleanup.yml` and its wrapper
`ci/run-cleanup.sh`.

The workflow and the wrapper are judged by the same contract the stage
workflows' suites enforce: the four-workflow `workflow_run` trigger, the
least-privilege token (job-level `actions: write` only), full-SHA-pinned
actions, and the committed classification as the wrapper's only deletion
list. The wrapper is exercised with a stubbed `gh` on PATH — no network,
no real run — so the fail-closed guards and the exact deletion set are
provable offline.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CLEANUP_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "cleanup.yml"
CLEANUP_WRAPPER = REPO_ROOT / "ci" / "run-cleanup.sh"
CLASSIFICATION = REPO_ROOT / "ci" / "transient-artifacts.list"
STAGE_WORKFLOWS = ("check", "build", "package", "secure")
PINNED_RUNNER = "ubuntu-24.04"

RUN_ID = "1234567890"
API_BASE = "https://api.github.test"
REPOSITORY = "owner/project"
TOKEN = "stub-token-abc123"

# The listing the stub serves: the triggering run's artifacts — transients
# beside the evidence a failing gate publishes. The wrapper must delete
# exactly the transient names and leave the evidence untouched.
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


# --- the workflow ---------------------------------------------------------------


def _cleanup() -> dict:
    """The committed cleanup workflow (the suite fails while the file is
    absent)."""
    return yaml.safe_load(CLEANUP_WORKFLOW.read_text(encoding="utf-8"))


def _triggers(doc: dict) -> object:
    """The `on` block: PyYAML parses the bare key `on` as the boolean True."""
    return doc.get("on") or doc.get(True) or {}


def test_the_cleanup_triggers_on_the_four_stage_workflows() -> None:
    """`workflow_run` over exactly the four stage workflows, on completion
    — success and failure alike (design D3): every completed run's
    transients are pruned, whatever its conclusion."""
    doc = _cleanup()
    triggers = _triggers(doc)
    assert set(triggers) == {"workflow_run"}, sorted(triggers)
    run = triggers["workflow_run"]
    assert sorted(run["workflows"]) == sorted(STAGE_WORKFLOWS), sorted(run["workflows"])
    assert run["types"] == ["completed"], run["types"]


def test_the_cleanup_job_grants_only_the_actions_write_scope() -> None:
    """Least privilege (design D3): nothing at workflow level, and the
    single job's token is exactly `actions: write` at job level — the
    artifact-management scope, nothing beside it."""
    doc = _cleanup()
    assert doc.get("permissions") == {}, doc.get("permissions")
    jobs = doc.get("jobs") or {}
    assert len(jobs) == 1, sorted(jobs)
    for name, job in jobs.items():
        assert job.get("permissions") == {"actions": "write"}, (
            f"job '{name}' must grant exactly actions: write at job level,"
            f" found {job.get('permissions')!r}"
        )


def test_every_cleanup_action_is_pinned_by_full_sha() -> None:
    import re

    doc = _cleanup()
    for name, job in (doc.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            uses = step.get("uses")
            if uses is not None:
                assert re.fullmatch(r"[^@]+@[0-9a-f]{40}", uses), (
                    f"job '{name}' uses an action not pinned by full commit"
                    f" SHA: '{uses}'"
                )


def test_the_cleanup_runs_on_the_pinned_runner() -> None:
    doc = _cleanup()
    for name, job in (doc.get("jobs") or {}).items():
        assert job.get("runs-on") == PINNED_RUNNER, (
            f"job '{name}' must run on the pinned '{PINNED_RUNNER}'"
        )


def test_the_cleanup_references_no_repository_secret() -> None:
    """The token is the job's own (`github.token`), passed to the wrapper's
    client through its environment — no repository secret is referenced."""
    text = CLEANUP_WORKFLOW.read_text(encoding="utf-8")
    assert "${{ secrets." not in text
    assert "${{ github.token }}" in text


def test_the_cleanup_deletes_exactly_the_committed_list() -> None:
    """The wrapper's only deletion list is `ci/transient-artifacts.list`:
    the workflow passes the committed file by path, and the single step
    calls the committed wrapper."""
    doc = _cleanup()
    job = next(iter((doc.get("jobs") or {}).values()))
    env = job.get("env") or {}
    assert env.get("TRANSIENT_ARTIFACTS_LIST") == "ci/transient-artifacts.list", (
        f"the cleanup must consume ci/transient-artifacts.list, found"
        f" {env.get('TRANSIENT_ARTIFACTS_LIST')!r}"
    )
    assert env.get("WORKFLOW_RUN_ID") == "${{ github.event.workflow_run.id }}", (
        f"the cleanup must address the triggering run, found"
        f" {env.get('WORKFLOW_RUN_ID')!r}"
    )
    steps = [
        step
        for step in job.get("steps") or []
        if "run" in step and "uses" not in step
    ]
    assert len(steps) == 1, "the cleanup runs the wrapper in a single step"
    assert "ci/run-cleanup.sh" in steps[0]["run"], steps[0]["run"]


# --- the wrapper -----------------------------------------------------------------


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(CLEANUP_WRAPPER, root / "ci" / "run-cleanup.sh")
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
        [str(sandbox / "ci" / "run-cleanup.sh")],
        env=_guard_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _deleted(sandbox: Path) -> list[str]:
    log = sandbox / "deleted.log"
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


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
        [str(sandbox / "ci" / "run-cleanup.sh")],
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
        [str(sandbox / "ci" / "run-cleanup.sh")],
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
    """The happy path, hermetically: the listing returns the triggering
    run's transients beside its evidence, and the wrapper deletes exactly
    the names the committed classification calls transient — every listed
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


def test_wrapper_addresses_only_the_triggering_run(sandbox: Path) -> None:
    """The listing is the run-scoped endpoint addressed by the triggering
    run id: no artifact of any other run is ever listed or deleted."""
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
