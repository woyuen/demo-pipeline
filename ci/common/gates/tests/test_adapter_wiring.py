"""The provider adapter wiring (dependency-driven scheduling, design D6).

The adapter is parsed with PyYAML (pinned in requirements.txt) and every job
is checked against the scheduling contract: explicit needs everywhere, stage
membership, the removed gates referenced nowhere, the image build chain
starting at pipeline start, no gate policy (threshold, flag, exit-code
mapping) inline in the YAML, and the artifact retention contract of the
prune-transient-artifacts change (every artifact-publishing job classified
in the committed list, the transient windows present, the evidence blocks
without one).
"""

import copy
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
TRANSIENT_ARTIFACTS = REPO_ROOT / "ci/common/transient-artifacts.list"
TRANSIENT_WINDOW = "1 hour"
TRANSIENT_CLASS = "transient"
EVIDENCE_CLASS = "evidence"


def _classification() -> dict[str, str]:
    """The committed artifact classification: GitLab job -> class.

    The file's format is one identity per line,
    `<github-upload-name> <gitlab-job> <class>`, with `-` where a provider
    has no counterpart (the grype-db transport); the parsed form here is
    the GitLab side only.
    """
    classes: dict[str, str] = {}
    for line in TRANSIENT_ARTIFACTS.read_text(encoding="utf-8").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        fields = line.split()
        assert len(fields) == 3, f"malformed classification line: '{line}'"
        _github_name, gitlab_job, artifact_class = fields
        assert artifact_class in (TRANSIENT_CLASS, EVIDENCE_CLASS), (
            f"unknown class '{artifact_class}' in ci/common/transient-artifacts.list"
        )
        if gitlab_job == "-":
            continue
        assert classes.get(gitlab_job, artifact_class) == artifact_class, (
            f"gitlab job '{gitlab_job}' classified with two classes in"
            " ci/transient-artifacts.list"
        )
        classes[gitlab_job] = artifact_class
    return classes


def _retention_defects(
    jobs: dict[str, dict], classes: dict[str, str]
) -> list[str]:
    """The retention contract over a job set (design D1, D2): every
    artifact-publishing job is classified; a transient block carries
    `expire_in: 1 hour` and nothing else; an evidence block carries no
    expiration. The same function judges the committed adapter and the
    deliberately bad samples."""
    defects = []
    publishers = sorted(name for name, job in jobs.items() if "artifacts" in job)
    for name in publishers:
        block = jobs[name]["artifacts"]
        if name not in classes:
            defects.append(
                f"retention: job '{name}' publishes artifacts but is"
                " classified in no ci/common/transient-artifacts.list line"
            )
            continue
        job_class = classes[name]
        if "expire_in" in block:
            expire = block["expire_in"]
            if job_class != TRANSIENT_CLASS:
                defects.append(
                    f"retention: job '{name}' is classified '{job_class}'"
                    f" but declares expire_in: {expire!r} (evidence keeps"
                    " the platform default)"
                )
            elif expire != TRANSIENT_WINDOW:
                defects.append(
                    f"retention: transient job '{name}' must expire in"
                    f" '{TRANSIENT_WINDOW}', found {expire!r}"
                )
        elif job_class == TRANSIENT_CLASS:
            defects.append(
                f"retention: transient job '{name}' declares no"
                f" expire_in (the '{TRANSIENT_WINDOW}' window)"
            )
    for name, artifact_class in sorted(classes.items()):
        if name not in jobs:
            defects.append(
                f"retention: ci/common/transient-artifacts.list classifies job"
                f" '{name}' which publishes no artifacts in the adapter"
            )
        elif artifact_class == TRANSIENT_CLASS and "artifacts" not in jobs[name]:
            defects.append(
                f"retention: job '{name}' is classified transient but"
                " publishes no artifacts"
            )
    return defects


def test_the_artifact_retention_conforms() -> None:
    """Every artifact-publishing job is classified; the transient blocks
    expire in one hour; the evidence blocks carry no expiration (design
    D1, D2 of the prune-transient-artifacts change)."""
    _, jobs = _adapter()
    defects = _retention_defects(jobs, _classification())
    assert defects == [], "\n".join(defects)


def test_an_evidence_job_listed_transient_is_refused() -> None:
    """The deliberate bad sample: an evidence job re-classified transient
    fails the check naming the job (its block carries no expiration)."""
    jobs = _adapter()[1]
    classes = dict(_classification())
    evidence_job = next(
        name
        for name in sorted(jobs)
        if "artifacts" in jobs[name] and classes.get(name) == EVIDENCE_CLASS
    )
    classes[evidence_job] = TRANSIENT_CLASS
    defects = _retention_defects(jobs, classes)
    assert any(evidence_job in defect for defect in defects), defects


def test_a_transient_job_missing_its_window_is_refused() -> None:
    """The deliberate bad sample: a transient block stripped of its
    `expire_in` fails the check naming the job."""
    jobs = copy.deepcopy(_adapter()[1])
    classes = _classification()
    transient_job = next(
        name for name in sorted(classes) if classes[name] == TRANSIENT_CLASS
    )
    del jobs[transient_job]["artifacts"]["expire_in"]
    defects = _retention_defects(jobs, classes)
    assert any(transient_job in defect for defect in defects), defects


def test_an_unclassified_publishing_job_is_refused() -> None:
    """The deliberate bad sample: an artifact-publishing job whose
    classification line is removed fails the check naming the job —
    fail closed on the classification itself (design D1)."""
    jobs = _adapter()[1]
    classes = dict(_classification())
    publisher = next(
        name
        for name in sorted(jobs)
        if "artifacts" in jobs[name] and name in classes
    )
    del classes[publisher]
    defects = _retention_defects(jobs, classes)
    assert any(publisher in defect for defect in defects), defects


def _adapter() -> tuple[list[str], dict[str, dict]]:
    """Every declared job (templates only; the root file declares none)."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    stages = list(root.get("stages", []))
    jobs: dict[str, dict] = {}
    for template in sorted((REPO_ROOT / "ci" / "gitlab").glob("*.yml")):
        doc = yaml.safe_load(template.read_text(encoding="utf-8")) or {}
        for name, job in doc.items():
            if isinstance(job, dict) and "script" in job:
                jobs[name] = job
    return stages, jobs


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    return list(needs)


# The lint job's command set (user decision 2026-12-13, the gate-logic
# job's two-command precedent): the whole compilation universe — the
# sources, the tests and the test configuration, which `pnpm build` does
# not compile and the test runner's transform never type-checks — is
# enforced by CI, not only by the locally bypassable hooks.
_LINT_COMMANDS = ["pnpm lint", "pnpm typecheck"]


def test_the_lint_job_runs_the_type_check_beside_the_lint() -> None:
    jobs = _adapter()[1]
    assert jobs["lint"]["script"] == _LINT_COMMANDS, jobs["lint"]["script"]


def test_every_job_declares_explicit_needs() -> None:
    _, jobs = _adapter()
    undeclared = sorted(name for name, job in jobs.items() if "needs" not in job)
    assert undeclared == [], (
        f"jobs without an explicit needs key (they would wait for their whole"
        f" stage): {undeclared}"
    )


def test_every_job_belongs_to_a_declared_stage() -> None:
    stages, jobs = _adapter()
    unassigned = sorted(
        name for name, job in jobs.items() if job.get("stage") not in stages
    )
    assert unassigned == [], f"jobs outside the declared stages: {unassigned}"


def test_needs_reference_declared_jobs_in_no_later_stage() -> None:
    stages, jobs = _adapter()
    for name, job in jobs.items():
        for need in _needs(job):
            assert need in jobs, f"{name} needs undeclared job '{need}'"
            assert stages.index(job["stage"]) >= stages.index(jobs[need]["stage"]), (
                f"{name} ({job['stage']}) needs '{need}'"
                f" ({jobs[need]['stage']}), a later stage"
            )


def test_no_template_references_the_removed_gates() -> None:
    _, jobs = _adapter()
    removed = ("vuln-db", "container-scan", "trivy-db", "trivy-image")
    for name, job in jobs.items():
        scripts = job.get("script", [])
        scripts = [scripts] if isinstance(scripts, str) else scripts
        for script in scripts:
            for token in removed:
                assert token not in script, (
                    f"{name}: script references the removed gate '{token}': {script}"
                )
    for template in (REPO_ROOT / "ci" / "gitlab").glob("*.yml"):
        assert "vuln-db" not in template.name
    assert not (REPO_ROOT / "ci" / "gitlab" / "vuln-db.yml").exists()


def test_the_repository_cbom_pass_starts_at_pipeline_start() -> None:
    """The repository CBOM pass consumes only the checkout (design D3): it
    needs no upstream job and starts when the pipeline starts, like the
    image build — off the post-build critical path."""
    _, jobs = _adapter()
    assert _needs(jobs["cbom-repo"]) == [], (
        "cbom-repo must start at pipeline start (needs: []): its scan"
        " consumes the checkout alone"
    )


def test_the_repository_cbom_job_runs_the_pinned_wrapper_on_alpine() -> None:
    """The merged trivial pair (design D4): the job installs cdxgen's `cbom`
    at job start, then makes one call into the committed wrapper — no flags,
    no gate policy inline. The document is published even on failure."""
    _, jobs = _adapter()
    job = jobs["cbom-repo"]
    assert job["image"] == "$ALPINE_IMAGE"
    assert job["before_script"] == ["ci/common/tools/install-cbom.sh"]
    assert job["script"] == ["ci/common/wrappers/run-cbom-repo.sh"]
    artifacts = job["artifacts"]
    assert artifacts["when"] == "always"
    assert "reports/cbom.repo.cdx.json" in artifacts["paths"]


def test_the_image_cbom_job_scans_the_staged_digest_on_the_theia_image() -> None:
    """The image CBOM pass (design D4): it runs on the pinned
    CBOMKIT_THEIA_IMAGE — whose entrypoint IS the tool (measured on the
    first real run: the job script arrived as `cbomkit-theia sh …` and died
    with `unknown command "sh"`) — so the entrypoint is cleared and the
    wrapper runs in the image's shell. One call into the wrapper with no
    flags inline, and the document is published even on failure."""
    _, jobs = _adapter()
    job = jobs["cbom-image"]
    image = job["image"]
    assert image.get("name") == "$CBOMKIT_THEIA_IMAGE"
    assert image.get("entrypoint") == [""]
    # The image's entrypoint IS the tool at /app/cbomkit-theia (measured on
    # the first real run): the tool path is pinned as a job variable the
    # wrapper consumes fail-closed.
    assert (job.get("variables") or {}).get("CBOMKIT_THEIA_BIN") == (
        "/app/cbomkit-theia"
    )
    assert job["script"] == ["ci/common/wrappers/run-cbom-image.sh"]
    assert "cbomkit-theia" not in " ".join(job["script"])
    artifacts = job["artifacts"]
    assert artifacts["when"] == "always"
    assert "reports/cbom.image.cdx.json" in artifacts["paths"]


def test_the_image_cbom_job_consumes_the_staged_digest() -> None:
    """The image pass consumes the digest the build recorded (design D4):
    the dotenv handoff is the declared dependency."""
    _, jobs = _adapter()
    job = jobs["cbom-image"]
    assert _needs(job) == ["docker-build"]
    assert job["dependencies"] == ["docker-build"]


def test_the_cbom_merge_preparation_runs_on_python_and_publishes_the_contract() -> None:
    """The merge preparation (design D5): Python gate logic on PYTHON_IMAGE
    — one call, no flags — whose dotenv report carries the execution job's
    argv, published even on failure."""
    _, jobs = _adapter()
    job = jobs["cbom-merge-prepare"]
    assert job["image"] == "$PYTHON_IMAGE"
    assert job["script"] == ["PYTHONPATH=ci/common python3 -m gates.supply_chain cbom"]
    artifacts = job["artifacts"]
    assert artifacts["when"] == "always"
    assert artifacts["reports"]["dotenv"] == "reports/supply-chain-cbom.env"


def test_the_cbom_inputs_travel_through_the_preparation() -> None:
    """The contract cannot carry files (design D5): the two scan-pass
    documents must reach the execution job through its dependency, so the
    merge preparation re-publishes them — measured on the first real run:
    without the paths, `cbom-merge` died with DirectoryNotFoundException on
    reports/cbom.repo.cdx.json."""
    _, jobs = _adapter()
    paths = jobs["cbom-merge-prepare"]["artifacts"]["paths"]
    for document in ("reports/cbom.repo.cdx.json", "reports/cbom.image.cdx.json"):
        assert document in paths, (
            f"cbom-merge consumes {document} via the contract argv, but its"
            " only dependency (cbom-merge-prepare) does not publish it:"
            " the merge job never sees the input"
        )


def test_the_cbom_merge_execution_runs_on_alpine_with_the_installer() -> None:
    """The merge execution (design D2, D5): the pinned Alpine base with
    cyclonedx-cli installed at job start from its committed-digest release,
    one call into the wrapper, the version-keyed tarball cache, and the
    document published even on failure."""
    _, jobs = _adapter()
    job = jobs["cbom-merge"]
    assert job["image"] == "$ALPINE_IMAGE"
    assert job["before_script"] == ["ci/common/tools/install-cyclonedx-cli.sh"]
    assert job["script"] == ["ci/common/wrappers/run-cbom-merge.sh"]
    artifacts = job["artifacts"]
    assert artifacts["when"] == "always"
    assert "reports/cbom.cdx.json" in artifacts["paths"]
    assert (job["variables"] or {}).get("TARBALL_CACHE_DIR") == "ci/cache/tarball-cache"


def test_the_cbom_chain_is_scheduled_by_data_dependency() -> None:
    """The CBOM job graph (design D3): the merge preparation needs both
    scan passes, the execution needs the preparation — the CBOM chain joins
    the sign gate through cbom-merge."""
    _, jobs = _adapter()
    assert _needs(jobs["cbom-merge-prepare"]) == ["cbom-repo", "cbom-image"]
    assert _needs(jobs["cbom-merge"]) == ["cbom-merge-prepare"]


def test_the_image_build_chain_starts_at_pipeline_start() -> None:
    _, jobs = _adapter()
    assert _needs(jobs["docker-build"]) == [], (
        "docker-build must start at pipeline start (needs: []), so the"
        " image is staged while the analysis gates still run"
    )


def test_the_image_build_declares_no_cache() -> None:
    """The build cache is removed (design D1, revised decision): the build
    stays cold and ephemeral — no project cache on the job."""
    _, jobs = _adapter()
    assert "cache" not in jobs["docker-build"]


def test_the_grype_prefetch_precedes_both_grype_gates() -> None:
    _, jobs = _adapter()
    assert "grype-db" in _needs(jobs["sca-prepare"])
    assert "grype-db" in _needs(jobs["supply-chain-vex-prepare"])


# The diff-scoped scans' full-history requirement (the measured amendment of
# 2026-12-04 on GitHub, its GitLab twin measured 2026-12-10): the two
# diff-scoped execution jobs resolve the platform's diff base from the git
# object store — a shallow fetch (the runner's default depth 50) cuts a
# long-lived branch's diff base out of the history, and the scan dies
# naming the missing sha.
_DIFF_SCOPED_JOBS = ("secrets", "sast")


def _git_depth_defects(jobs: dict[str, dict]) -> list[str]:
    defects = []
    for name in _DIFF_SCOPED_JOBS:
        declared = (jobs.get(name, {}).get("variables") or {}).get("GIT_DEPTH")
        if declared != "0":
            defects.append(
                f"the diff-scoped job '{name}' declares GIT_DEPTH {declared!r}:"
                " the full history (GIT_DEPTH: 0) is what keeps the"
                " platform's diff base in the object store"
            )
    return defects


def test_the_diff_scoped_jobs_fetch_the_full_history() -> None:
    _, jobs = _adapter()
    assert _git_depth_defects(jobs) == []


def test_a_diff_scoped_job_on_the_shallow_default_is_refused() -> None:
    """The deliberate bad sample: the diff-scoped job back on the runner's
    shallow default fails the check naming the job — the measured failure
    (the SARIF's silent `git cat-file -e` exit 1 on a diff base the depth
    window cut out)."""
    _, jobs = _adapter()
    mutated = copy.deepcopy(jobs)
    (mutated["sast"].get("variables") or {}).pop("GIT_DEPTH", None)
    defects = _git_depth_defects(mutated)
    assert any("'sast'" in defect for defect in defects), defects


def _rule_set_cache_defects(jobs: dict[str, dict]) -> list[str]:
    """The rule-set cache contract (design D3 of the degrease change): the
    sast job declares a cache entry keyed on the committed rules
    configuration, path ci/cache/semgrep-cache/, pull-push. The same function
    judges the committed adapter and the deliberately bad samples."""
    defects = []
    job = jobs.get("sast", {})
    caches = job.get("cache") or []
    entries = caches if isinstance(caches, list) else [caches]
    matches = [
        entry
        for entry in entries
        if any(str(p).rstrip("/") == "ci/cache/semgrep-cache" for p in (entry.get("paths") or []))
    ]
    if not matches:
        defects.append(
            "the sast job declares no rule-set cache entry (ci/cache/semgrep-cache/)"
        )
        return defects
    entry = matches[0]
    key = entry.get("key")
    if not isinstance(key, dict) or key.get("files") != ["ci/common/semgrep/semgrep-rules.list"]:
        defects.append(
            "the rule-set cache must be keyed on ci/common/semgrep/semgrep-rules.list,"
            f" found {key!r}"
        )
    if entry.get("policy") != "pull-push":
        defects.append(
            f"the rule-set cache must be pull-push, found {entry.get('policy')!r}"
        )
    return defects


def test_the_sast_job_caches_the_rule_set_keyed_on_the_pin() -> None:
    _, jobs = _adapter()
    assert _rule_set_cache_defects(jobs) == []


def test_a_sast_job_missing_its_rule_set_cache_is_refused() -> None:
    """The deliberate bad sample: the sast job stripped of its rule-set
    cache entry fails the check naming the job."""
    jobs = copy.deepcopy(_adapter()[1])
    del jobs["sast"]["cache"]
    defects = _rule_set_cache_defects(jobs)
    assert any("sast" in defect for defect in defects), defects


def test_a_rule_set_cache_keyed_on_the_wrong_file_is_refused() -> None:
    """The deliberate bad sample: the cache key pointed at another pin
    file fails the check — the entry must change with the rules sha bump."""
    jobs = copy.deepcopy(_adapter()[1])
    jobs["sast"]["cache"]["key"]["files"] = ["ci/common/tools/tool-versions.list"]
    defects = _rule_set_cache_defects(jobs)
    assert any("ci/common/semgrep/semgrep-rules.list" in defect for defect in defects), defects


def _contract_downloader(job: dict) -> set[str]:
    """The jobs whose artifacts the job downloads: the explicit
    `dependencies` list when declared, every needed job otherwise
    (GitLab's default)."""
    explicit = job.get("dependencies")
    if explicit is None:
        return set(_needs(job))
    return set(explicit)


def test_the_grype_prefetch_publishes_the_verified_database_contract() -> None:
    """The prefetch's contract (design D2 of the degrease change): the
    dotenv the consuming preparations validate instead of the database
    bytes, published with the one-hour transient window."""
    _, jobs = _adapter()
    block = jobs["grype-db"]["artifacts"]
    assert block.get("reports", {}).get("dotenv") == "reports/grype-db-ok.env"
    assert block["expire_in"] == "1 hour"


def test_the_grype_gates_preparations_download_the_contract_not_the_cache() -> None:
    """The preparations validate the contract (design D2): the grype-db
    artifact reaches them, and their pull-only grype-db cache declarations
    are gone — two full-database cache restores saved per pipeline."""
    _, jobs = _adapter()
    for name in ("sca-prepare", "supply-chain-vex-prepare"):
        assert "grype-db" in _contract_downloader(jobs[name]), (
            f"{name} validates the grype-db contract, so the grype-db"
            " artifact must reach it"
        )
        caches = jobs[name].get("cache") or []
        entries = caches if isinstance(caches, list) else [caches]
        assert all(
            "grype-db" not in str(entry.get("key")) for entry in entries
        ), f"{name} still declares a grype-db cache: {entries}"


def test_the_gitlab_only_contract_is_classified_transient() -> None:
    """The GitLab-only contract identity (design D2 of the degrease
    change): `- grype-db transient` — no GitHub counterpart until the
    follow-up change rewires the rewritten prefetch."""
    classes = _classification()
    assert classes.get("grype-db") == TRANSIENT_CLASS


def test_a_misclassified_gitlab_only_contract_is_refused() -> None:
    """The deliberate bad sample: the grype-db contract re-classified
    evidence fails the check naming the job — its block carries the
    one-hour window the evidence class forbids."""
    jobs = copy.deepcopy(_adapter()[1])
    classes = dict(_classification())
    classes["grype-db"] = EVIDENCE_CLASS
    defects = _retention_defects(jobs, classes)
    assert any("grype-db" in defect for defect in defects), defects


def test_the_promotion_audits_the_complete_evidence_set() -> None:
    """The merged promotion pair (design D5): the promotion job itself needs
    the evidence of every gate (the wrapper audits it in-job before the
    copy), and the removed audit job is gone."""
    _, jobs = _adapter()
    needs = _needs(jobs["docker-promote"])
    for evidence_job in (
        "docker-build",
        "sast",
        "secrets",
        "sca",
        "iac",
        "supply-chain-sbom",
        "supply-chain-vex",
        "supply-chain-sign",
    ):
        assert evidence_job in needs, (
            f"docker-promote must audit the evidence of '{evidence_job}'"
        )
    assert "container-scan" not in needs
    assert "docker-promote-prepare" not in jobs


def test_a_failed_required_job_cancels_the_pipeline() -> None:
    """Any required job's failure stops the whole pipeline immediately: the
    root workflow cancels every running job (the user's decision of
    2026-12-02, overriding design D6's accepted sibling-completion cost)."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    auto_cancel = (root.get("workflow") or {}).get("auto_cancel") or {}
    assert auto_cancel.get("on_job_failure") == "all"


def test_a_newer_pipeline_cancels_the_outdated_ones() -> None:
    """A new pipeline on the same branch auto-cancels the outdated ones: the
    root workflow cancels every interruptible job of an older pipeline as
    soon as the new commit's pipeline starts, and every job inherits the
    default interruptible: true — so the whole older pipeline is canceled
    (the user's decision of 2026-12-02, never waste runtime). The project
    setting 'Auto-cancel redundant pipelines' must be enabled for the
    feature to apply at all (runner operator action, README)."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    auto_cancel = (root.get("workflow") or {}).get("auto_cancel") or {}
    assert auto_cancel.get("on_new_commit") == "interruptible"
    assert (root.get("default") or {}).get("interruptible") is True


def _workflow_rules_defects(root: dict) -> list[str]:
    """The trigger policy (design D3 of harden-pipeline-isolation, guarded
    since the restrict-fork-mr-pipelines change): one pipeline per commit
    state — merge-request pipelines for change requests opened within the
    project (a fork's merge request starts no pipeline: the monthly
    shared-runner budget stays dedicated to the trunk), branch pipelines
    only for the default branch, and an open merge request suppresses the
    branch pipeline. The same function judges the committed root and the
    deliberately bad samples."""
    defects = []
    rules = (root.get("workflow") or {}).get("rules") or []
    conditions = [rule.get("if") for rule in rules]
    expected = [
        (
            '$CI_PIPELINE_SOURCE == "merge_request_event" && '
            "$CI_MERGE_REQUEST_SOURCE_PROJECT_ID == $CI_PROJECT_ID"
        ),
        "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH",
    ]
    if conditions != expected:
        defects.append(
            f"the root's workflow rules are {conditions}: the dedup recipe"
            f" is {expected} (merge-request pipelines guarded to same-project"
            " change requests, default-branch branch pipelines, an open merge"
            " request suppressing the branch pipeline)"
        )
    return defects


def test_the_root_declares_the_dedup_workflow_rules() -> None:
    """The trigger policy asserted offline: the root declares the dedup
    recipe — a push to a branch with an open merge request starts exactly
    one pipeline (the merge-request run); a push to a branch without an
    open change request starts none; the default branch's push starts the
    branch pipeline."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    assert _workflow_rules_defects(root) == []


def test_a_root_without_the_workflow_rules_is_refused() -> None:
    """The deliberate bad sample: a root whose workflow declares no rules
    fails the check naming the missing recipe — every branch push would
    start a pipeline, doubling with the merge-request run."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    mutated = dict(root)
    mutated["workflow"] = {k: v for k, v in (root.get("workflow") or {}).items() if k != "rules"}
    defects = _workflow_rules_defects(mutated)
    assert any("workflow rules" in defect for defect in defects), defects


def test_a_root_with_an_open_recipe_is_refused() -> None:
    """The deliberate bad sample: the classic duplicate-pipeline recipe —
    branch pipelines for every branch beside the merge-request pipelines —
    fails the check naming the wrong conditions."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    mutated = dict(root)
    mutated["workflow"] = {
        **(root.get("workflow") or {}),
        "rules": [{"if": "$CI_COMMIT_BRANCH"}],
    }
    defects = _workflow_rules_defects(mutated)
    assert any("$CI_COMMIT_BRANCH" in defect for defect in defects), defects


def test_a_root_with_an_unguarded_merge_request_recipe_is_refused() -> None:
    """The deliberate bad sample: the pre-guard recipe — a merge-request
    rule that starts a pipeline for any change request, a fork's included —
    fails the check naming the missing same-project restriction. This is
    the recipe the restrict-fork-mr-pipelines change replaced: without the
    guard, every fork's merge request spends the shared-runner minutes the
    trunk runs need."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    mutated = dict(root)
    mutated["workflow"] = {
        **(root.get("workflow") or {}),
        "rules": [
            {"if": '$CI_PIPELINE_SOURCE == "merge_request_event"'},
            {"if": "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH"},
        ],
    }
    defects = _workflow_rules_defects(mutated)
    assert any(
        "$CI_MERGE_REQUEST_SOURCE_PROJECT_ID" in defect for defect in defects
    ), defects


def test_the_promotion_runs_on_the_pinned_alpine_base() -> None:
    """The promotion job (design D1 of the regctl change): its image is the
    pinned ALPINE_IMAGE base — the grype-db shape, regctl installed at job
    start by the committed-digest installer — and no tool-image container
    form remains: no registry's manifest retention can break the pull."""
    _, jobs = _adapter()
    job = jobs["docker-promote"]
    assert job.get("image") == "$ALPINE_IMAGE"
    assert job.get("before_script") == ["ci/common/tools/install-regctl.sh"]
    assert job.get("script") == ["ci/common/wrappers/run-docker-promote.sh"]


def test_a_promotion_hosting_drift_is_refused() -> None:
    """The deliberately non-conforming sample: re-hosting the promotion on
    a tool image (the removed skopeo shape, entrypoint cleared) trips the
    promotion-hosting contract — both frozen conditions fail on the
    mutated adapter, naming the drift."""
    _, jobs = _adapter()
    mutated = copy.deepcopy(jobs)
    mutated["docker-promote"]["image"] = {
        "name": "$SKOPEO_IMAGE",
        "entrypoint": [""],
    }
    mutated["docker-promote"].pop("before_script", None)
    with pytest.raises(AssertionError):
        assert mutated["docker-promote"].get("image") == "$ALPINE_IMAGE"
    with pytest.raises(AssertionError):
        assert mutated["docker-promote"].get("before_script") == [
            "ci/common/tools/install-regctl.sh"
        ]


def test_root_image_variables_match_the_pinned_file() -> None:
    """Single source of image identity: every ci/common/tools/tool-images.env entry is
    declared once in the root variables block with the same value, and the
    root declares no image variable the pinned file does not pin. The
    emulation entries are the documented exception (local-emulation change,
    design D3): they are local-only — no adapter job pulls them, and the
    adapter stays byte-for-byte unchanged."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    variables = root.get("variables") or {}
    emulation = frozenset({"LOCAL_REGISTRY_IMAGE", "ACT_RUNNER_IMAGE", "ACT_NODE_IMAGE"})
    pinned: dict[str, str] = {}
    for line in (REPO_ROOT / "ci" / "common" / "tools" / "tool-images.env").read_text(
        encoding="utf-8"
    ).splitlines():
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        assert sep, f"malformed entry in ci/common/tools/tool-images.env: '{line}'"
        pinned[name] = value
    for name, value in pinned.items():
        if name in emulation:
            continue
        assert variables.get(name) == value, (
            f"the root variables value for {name} does not match the pinned"
            f" reference in ci/common/tools/tool-images.env"
        )
    extra = sorted(
        name for name in variables if name.endswith("_IMAGE") and name not in pinned
    )
    assert extra == [], f"image variables without a pinned entry: {extra}"


def test_the_installer_jobs_carry_the_version_scoped_tarball_cache() -> None:
    """Design D3: every job that runs an installer declares the tarball
    cache — one entry per tool, keyed on the tool version file, so a version
    bump changes the key and a retired version's tarball is never used."""
    _, jobs = _adapter()
    expected = {
        "supply-chain-sbom": "syft-release",
        "sca": "grype-release",
        "supply-chain-vex": "grype-release",
        "supply-chain-sign": "cosign-release",
        "grype-db": "grype-release",
        "cbom-repo": "cdxgen-release",
        "cbom-merge": "cyclonedx-release",
        "docker-promote": "regctl-release",
    }
    for name, prefix in expected.items():
        caches = jobs[name].get("cache") or []
        caches = caches if isinstance(caches, list) else [caches]
        tarball = [c for c in caches if "ci/cache/tarball-cache/" in (c.get("paths") or [])]
        assert len(tarball) == 1, f"{name}: no tarball cache declared"
        key = tarball[0].get("key") or {}
        assert key.get("prefix") == prefix
        assert list(key.get("files") or []) == ["ci/common/tools/tool-versions.list"]
        assert tarball[0].get("policy") == "pull-push"
        # The helper only caches when the variable names the directory: the
        # cache declaration and the variable are one contract.
        assert (jobs[name].get("variables") or {}).get("TARBALL_CACHE_DIR") == (
            "ci/cache/tarball-cache"
        )


def test_no_gate_policy_appears_inline() -> None:
    _, jobs = _adapter()
    policy_tokens = ("--fail-on", "--severity", "--exit-code", "--hard-fail-on")
    for name, job in jobs.items():
        scripts = job.get("script", [])
        scripts = [scripts] if isinstance(scripts, str) else scripts
        for script in scripts:
            for token in policy_tokens:
                assert token not in script, (
                    f"{name}: the gate policy token '{token}' belongs to the"
                    f" preparation, not to the adapter: {script}"
                )


# --- the network-isolation classification (design D1 of the
# harden-pipeline-isolation change): the committed data file names, per
# provider, the gates that run network-isolated, the residual, and the
# networked-by-design exclusion. GitLab's isolation declaration is the
# dedicated runner tag: the two clean job containers run on the
# network-isolated runner (its config.toml carries network_mode = "none";
# the runner's helper container performs the checkout). A tag-only
# declaration is the per-job mechanism GitLab's Docker executor offers —
# the runner's own network mode is runner-global (advanced configuration),
# so the tag is what scopes it to exactly these jobs.

ISOLATION_LIST = REPO_ROOT / "ci" / "common" / "gates" / "network-isolation.list"
ISOLATED_RUNNER_TAG = "network-isolated"


def _isolation_entries() -> dict[tuple[str, str], str]:
    """The committed isolation classification: (provider, job) -> class.
    A residual entry must carry its reason — committed data, never
    silence."""
    entries: dict[tuple[str, str], str] = {}
    for line in ISOLATION_LIST.read_text(encoding="utf-8").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        fields = line.split()
        assert len(fields) >= 3, f"malformed isolation line: '{line}'"
        provider, artifact_class, job = fields[:3]
        assert artifact_class in ("isolated", "residual", "excluded"), (
            f"unknown class '{artifact_class}' in {ISOLATION_LIST.name}: '{line}'"
        )
        if artifact_class == "residual":
            assert len(fields) > 3, f"residual entry without its reason: '{line}'"
        assert entries.get((provider, job), artifact_class) == artifact_class
        entries[(provider, job)] = artifact_class
    return entries


def _network_isolation_defects(jobs: dict[str, dict]) -> list[str]:
    """The GitLab isolation contract (design D1 of harden-pipeline-isolation,
    amended 2026-12-10): GitLab's hosting form isolates nothing — the
    runner's network mode is global to the helper and build containers
    alike (verified in the runner source), so every offline-capable gate
    is the committed residual and no job carries the dedicated-runner tag.
    The same function judges the committed adapter and the deliberately
    bad samples."""
    defects = []
    entries = _isolation_entries()
    gitlab = {
        job: artifact_class
        for (provider, job), artifact_class in entries.items()
        if provider == "gitlab" and artifact_class in ("isolated", "residual")
    }
    for job, artifact_class in sorted(gitlab.items()):
        if job not in jobs:
            defects.append(
                f"the gitlab isolation classification names '{job}', which"
                " declares no adapter job"
            )
            continue
        tags = jobs[job].get("tags") or []
        if artifact_class == "isolated" and ISOLATED_RUNNER_TAG not in tags:
            defects.append(
                f"the isolated job '{job}' declares no '{ISOLATED_RUNNER_TAG}'"
                " runner tag: its container would run with network access"
            )
        if artifact_class == "residual" and ISOLATED_RUNNER_TAG in tags:
            defects.append(
                f"the residual job '{job}' declares the '{ISOLATED_RUNNER_TAG}'"
                " tag its hosting form cannot support"
            )
    for name in sorted(jobs):
        if ISOLATED_RUNNER_TAG in (jobs[name].get("tags") or []) and gitlab.get(name) != "isolated":
            defects.append(
                f"job '{name}' carries the '{ISOLATED_RUNNER_TAG}' tag but is"
                " in no gitlab isolated-set entry"
            )
    return defects


def test_the_gitlab_isolation_declaration_conforms() -> None:
    """The committed tree: GitLab's hosting form isolates nothing — the
    runner's network mode is global to the helper and build containers
    (verified in the runner source, 2026-12-10), so every offline-capable
    gate is the committed residual and the dedicated-runner tag lives
    nowhere (its absence is what keeps a job from being scheduled on a
    runner that cannot clone)."""
    _, jobs = _adapter()
    assert _network_isolation_defects(jobs) == []
    tagged = [
        name
        for name, job in jobs.items()
        if ISOLATED_RUNNER_TAG in (job.get("tags") or [])
    ]
    assert tagged == [], tagged


def test_a_tagged_job_is_refused() -> None:
    """The deliberate bad sample: any job claiming the dedicated-runner tag
    fails the check naming the job — GitLab's network mode is global to the
    helper and build containers, so the tag promises an isolation the
    platform cannot deliver (the runner would be too isolated to clone)."""
    _, jobs = _adapter()
    mutated = copy.deepcopy(jobs)
    mutated["secrets"]["tags"] = [ISOLATED_RUNNER_TAG]
    defects = _network_isolation_defects(mutated)
    assert any("'secrets'" in defect for defect in defects), defects


def test_a_tag_outside_the_isolated_set_is_refused() -> None:
    """The deliberate bad sample (the other direction): the tag on a job
    the classification does not isolate fails the check naming the job —
    the committed data is the classification."""
    _, jobs = _adapter()
    mutated = copy.deepcopy(jobs)
    mutated["docker-build"]["tags"] = [ISOLATED_RUNNER_TAG]
    defects = _network_isolation_defects(mutated)
    assert any("'docker-build'" in defect for defect in defects), defects


def test_the_residual_entries_carry_their_reason() -> None:
    """The residual is committed data, never silence: the gitlab residual
    set is every offline-capable gate — the seven job containers the
    runner network constraint covers, each with a reason naming it."""
    residual = {
        job
        for (provider, job), artifact_class in _isolation_entries().items()
        if provider == "gitlab" and artifact_class == "residual"
    }
    assert residual == {
        "sast", "sca", "supply-chain-vex", "cbom-repo", "cbom-merge",
        "secrets", "iac",
    }
