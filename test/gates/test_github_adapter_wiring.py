"""The GitHub adapter wiring (design D1-D7 of the single-run change): one
run per push composed by a caller over two reusable cluster files, four
local composite actions, evidence-only artifacts, and per-run cache
handoffs. The suite is hermetic: PyYAML parses the committed files, no
network, no platform.

Enforced here: the union of the two cluster files is job-for-job the union
of the four GitLab stage templates (same names, identical commands, the
same dependency edges), each job declared once; the composites are
policy-free and referenced only by their in-repo paths; every image
reference is the identical pinned entry of ci/common/tools/tool-images.env; least
privilege including the caller-level promotion; the prefetch declared
once with its per-run cache handoff; every gate contract and the database
transport riding per-run cache entries with exact run-naming keys (no
restore-keys fallback, no handoff uploaded as an artifact); the
classification conformance; and the single trigger set. Deliberately
non-conforming samples fail the same check functions that judge the
committed files.
"""

import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CALLER = REPO_ROOT / ".github" / "workflows" / "ci.yml"
CLUSTERS = (
    REPO_ROOT / ".github" / "workflows" / "analysis.yml",
    REPO_ROOT / ".github" / "workflows" / "supply-chain.yml",
)
TEMPLATES = tuple(
    REPO_ROOT / "ci" / "gitlab" / f"{stage}.yml"
    for stage in ("check", "build", "package", "secure")
)
COMPOSITES = {
    name: REPO_ROOT / ".github" / "actions" / name / "action.yml"
    for name in ("node-setup", "image-run", "publish", "fetch")
}
CLASSIFICATION = REPO_ROOT / "ci/common/transient-artifacts.list"

TRANSIENT_CLASS = "transient"
EVIDENCE_CLASS = "evidence"

CHECKOUT_SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"
CACHE_SHA = "55cc8345863c7cc4c66a329aec7e433d2d1c52a9"
UPLOAD_SHA = "cf430e030ddbb5b0abf93d22962f4752f3646cd9"
DOWNLOAD_SHA = "9000827ccba6bdab643e8b6fd33ac0654aef8333"

# The handoff identities: every job-boundary carrier that is not evidence.
# Each rides a run-scoped artifact (the platform measured the within-run
# cache unable to carry a handoff): the producer publishes with the
# one-day retention, the consumers download by name. The database
# transport carries the hidden stamp; the verification contract rides its
# own artifact.
HANDOFF_UPLOADS = {
    "secrets-contract": ("reports/secrets.env",),
    "sast-contract": ("reports/sast.env",),
    "iac-contract": ("reports/iac.env",),
    "sca-contract": ("reports/sca.env",),
    "cbom-transport": ("reports/cbom.cdx.json",),
    "cbom-contract": ("reports/supply-chain-cbom.env",),
    "vex-contract": ("reports/supply-chain-vex.env",),
    "sign-contract": ("reports/supply-chain-sign.env",),
    "grype-db": (".grypedb",),
    "grype-db-ok": ("reports/grype-db-ok.env",),
}

HANDOFF_PRODUCERS = {
    "secrets-contract": "secrets-prepare",
    "sast-contract": "sast-prepare",
    "iac-contract": "iac-prepare",
    "sca-contract": "sca-prepare",
    "cbom-transport": "cbom-merge-prepare",
    "cbom-contract": "cbom-merge-prepare",
    "vex-contract": "supply-chain-vex-prepare",
    "sign-contract": "supply-chain-sign-prepare",
    "grype-db": "grype-db",
    "grype-db-ok": "grype-db",
}

# The intended consumer set per handoff, where the needs graph is wider
# than the handoff's own reach: the verification contract is consumed by
# the preparations alone — the execution jobs consume the database.
HANDOFF_CONSUMERS = {
    "grype-db-ok": ("sca-prepare", "supply-chain-vex-prepare"),
    "grype-db": ("sca-prepare", "sca", "supply-chain-vex-prepare", "supply-chain-vex"),
}

# The evidence uploads, one per producer (design D4), with the files each
# carries. Every upload is classified evidence; no transient name is
# uploaded anywhere.
EVIDENCE_UPLOADS = {
    "image-digest": ("reports/image-digest.txt", "reports/image.env"),
    "kingfisher-sarif": ("reports/kingfisher.sarif",),
    "semgrep-sarif": ("reports/semgrep.sarif",),
    "trivy-iac-sarif": ("reports/trivy-iac.sarif",),
    "grype-sca": ("reports/grype-sca.json", "reports/grype-sca.sarif"),
    "cbom-repo": ("reports/cbom.repo.cdx.json",),
    "cbom-image": ("reports/cbom.image.cdx.json",),
    "cbom-merged": ("reports/cbom.cdx.json",),
    "sbom": (
        "reports/sbom.spdx.json",
        "reports/sbom.cdx.json",
        "reports/sbom.syft.json",
    ),
    "matcher": (
        "reports/grype.json",
        "reports/grype.cdx.json",
        "reports/grype.sarif",
        "reports/vex.openvex.json",
    ),
    "cosign-pub": ("reports/cosign.pub",),
    "cosign-bundles": (
        "reports/cosign-sbom-spdx.bundle.json",
        "reports/cosign-sbom-cdx.bundle.json",
        "reports/cosign-vex.bundle.json",
        "reports/cosign-cbom.bundle.json",
    ),
    "pushed-image": (
        "reports/pushed-image-digest.txt",
        "reports/pushed-image.env",
    ),
}

# The promotion (the caller's docker-promote job) downloads this complete
# set by name into reports/ — the wrapper's audited evidence set: every
# file ci/common/wrappers/run-docker-promote.sh audits. The CBOM scan passes' own
# documents (cbom-repo, cbom-image) are inputs of the merge chain, not of
# the promotion's audit.
PROMOTION_DOWNLOADS = frozenset(EVIDENCE_UPLOADS) - {
    "pushed-image",
    "cbom-repo",
    "cbom-image",
}

# Job-level permission exceptions (design D2): the registry writes, the
# image pulls, and the caller's supply-chain call grant (whose inner jobs
# scope themselves narrower).
_JOB_PERMISSION_EXCEPTIONS = {
    "docker-build": {"packages": "write"},
    "cbom-image": {"packages": "read"},
    "supply-chain-sbom": {"packages": "read"},
    "supply-chain-sign": {"packages": "write"},
    "docker-promote": {"packages": "write"},
    "prune-transients": {"actions": "write"},
    "supply-chain": {"packages": "write"},  # the call job's grant
}

# The caller's GitHub-only plumbing job: GitLab bounds its transients'
# residency by expire_in, so no template job prunes them — the parity
# union skips this one identity.
GITHUB_ONLY_JOBS = frozenset({"prune-transients"})


def _doc(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(doc: dict) -> object:
    """The `on` block: PyYAML parses the bare key `on` as the boolean True."""
    return doc.get("on") or doc.get(True) or {}


def _steps(job: dict) -> list[dict]:
    return [step for step in job.get("steps") or [] if isinstance(step, dict)]


def _paths(value: object) -> list[str]:
    """A cache path list: a multiline string or a list of strings."""
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    return [str(item) for item in (value or [])]


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _retention(step: dict) -> object:
    """The retention override a step declares: `retention-days` on a
    direct upload step, `retention` on the publish composite's input."""
    with_block = step.get("with") or {}
    if "retention-days" in with_block:
        return with_block["retention-days"]
    return with_block.get("retention")


def _uses(step: dict) -> str:
    return str(step.get("uses") or "")


def _run(step: dict) -> str:
    return str(step.get("run") or "")


def _call_scripts(job: dict) -> list[str]:
    """The commands a cluster job runs into its tool: the image-run
    composite's chained script split on its `&&` joins, or the plain run
    steps split the same way (the gate-logic wrapper pair). The
    contract-loader steps are GitHub transport plumbing (GitLab injects
    the dotenv natively) and never part of the parity."""
    scripts: list[str] = []
    for step in _steps(job):
        uses = _uses(step)
        run = _run(step)
        if run.startswith(".github/scripts/load-contract.sh"):
            continue
        if uses.startswith("./.github/actions/image-run"):
            script = str((step.get("with") or {}).get("script") or "")
        elif run:
            script = run
        else:
            continue
        scripts.extend(part.strip() for part in script.split("&&") if part.strip())
    return scripts


def _template_scripts(job: dict) -> list[str]:
    """The commands a GitLab template job runs: before_script + script."""
    return [*(job.get("before_script") or []), *(job.get("script") or [])]


def _pinned_images() -> dict[str, str]:
    entries = {}
    for line in (REPO_ROOT / "ci" / "common" / "tools" / "tool-images.env").read_text(
        encoding="utf-8"
    ).splitlines():
        name, _, value = line.partition("=")
        if name.endswith("_IMAGE"):
            entries[name] = value.strip()
    return entries


_JOB_KEYS = frozenset(
    {
        "stages",
        "include",
        "default",
        "workflow",
        "variables",
        "before_script",
        "after_script",
        "cache",
    }
)


def _gitlab_jobs() -> dict[str, dict]:
    """The GitLab templates' jobs: top-level mappings carrying a `script`."""
    jobs: dict[str, dict] = {}
    for template in TEMPLATES:
        doc = _doc(template)
        for name, job in doc.items():
            if name in _JOB_KEYS or not isinstance(job, dict):
                continue
            if "script" not in job:
                continue
            jobs[name] = job
    return jobs


def _cluster_jobs() -> tuple[dict[str, dict], dict[str, str]]:
    """The union of the cluster files' jobs, with the file each lives in."""
    jobs: dict[str, dict] = {}
    home: dict[str, str] = {}
    for cluster in CLUSTERS:
        doc = _doc(cluster)
        for name, job in (doc.get("jobs") or {}).items():
            jobs[name] = job
            home[name] = cluster.name
    return jobs, home


def _classification() -> dict[tuple[str, str], str]:
    """The committed classification: (identity, gitlab job) -> class."""
    classes: dict[tuple[str, str], str] = {}
    for line in CLASSIFICATION.read_text(encoding="utf-8").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        fields = line.split()
        assert len(fields) == 3, f"malformed classification line: '{line}'"
        identity, gitlab_job, artifact_class = fields
        assert artifact_class in (TRANSIENT_CLASS, EVIDENCE_CLASS)
        key = (identity, gitlab_job)
        assert classes.get(key, artifact_class) == artifact_class
        classes[key] = artifact_class
    return classes


# --- the check functions (shared by the committed files and the bad samples) --


def _composition_defects(caller: dict, clusters: list[dict]) -> list[str]:
    defects: list[str] = []
    triggers = _triggers(caller)
    if sorted(triggers) != ["pull_request", "push"]:
        defects.append(f"the caller's triggers are {sorted(triggers)}")
    calls = [
        str(job.get("uses") or "")
        for job in (caller.get("jobs") or {}).values()
        if str(job.get("uses") or "").startswith("./.github/workflows/")
    ]
    if sorted(calls) != ["./.github/workflows/analysis.yml", "./.github/workflows/supply-chain.yml"]:
        defects.append(f"the caller must call the two cluster files, found {sorted(calls)}")
    for cluster_doc in clusters:
        cluster_triggers = _triggers(cluster_doc)
        if sorted(cluster_triggers) != ["workflow_call"]:
            defects.append(
                f"a cluster file declares {sorted(cluster_triggers)}:"
                " a reusable workflow must declare only workflow_call"
            )
    group = str((caller.get("concurrency") or {}).get("group") or "")
    if "github.ref" not in group:
        defects.append("the caller declares no per-ref concurrency group")
    if not (caller.get("concurrency") or {}).get("cancel-in-progress"):
        defects.append("the caller's concurrency is not cancel-in-progress")
    return defects


def _union_defects(caller: dict, clusters: list[dict]) -> list[str]:
    defects: list[str] = []
    gitlab_jobs = _gitlab_jobs()
    cluster_jobs: dict[str, dict] = {}
    for cluster_doc in clusters:
        for name, job in (cluster_doc.get("jobs") or {}).items():
            if name in cluster_jobs:
                defects.append(f"job '{name}' is declared in two cluster files")
            cluster_jobs[name] = job
    # The caller's own jobs join the union (the promotion); its two call
    # jobs are the composition, not parity's object.
    for name, job in (caller.get("jobs") or {}).items():
        if str(job.get("uses") or "").startswith("./.github/workflows/"):
            continue
        if name in cluster_jobs:
            defects.append(f"job '{name}' is declared twice in the adapter")
        cluster_jobs[name] = job
    for name in sorted(set(gitlab_jobs) - set(cluster_jobs)):
        defects.append(f"template job '{name}' is missing from the cluster union")
    for name in sorted(set(cluster_jobs) - set(gitlab_jobs)):
        if name in GITHUB_ONLY_JOBS:
            continue
        defects.append(f"cluster job '{name}' exists in no GitLab template")
    # Job-for-job parity: the identical commands (the image-run composite's
    # chained script is the before_script/script pair), and the same needs
    # edges — the caller's two unit edges substitute for docker-promote's
    # cross-stage edges.
    promote_producers = {
        "docker-build",
        "sast",
        "secrets",
        "sca",
        "iac",
        "supply-chain-sbom",
        "supply-chain-vex",
        "supply-chain-sign",
    }
    for name in sorted(set(gitlab_jobs) & set(cluster_jobs)):
        template_steps = [s for s in _template_scripts(gitlab_jobs[name]) if s]
        cluster_steps = [s for s in _call_scripts(cluster_jobs[name]) if s]
        # The npm/pnpm setup steps exist only in the cluster jobs (the
        # GitLab .node template's twin): compare the gate commands only.
        gate_template = [s for s in template_steps if not s.startswith(("npm ", "pnpm "))]
        gate_cluster = [
            s
            for s in cluster_steps
            if not s.startswith(("npm ", "pnpm "))
            and "Install the pinned pnpm" not in s
        ]
        if [s.split() for s in gate_template] != [s.split() for s in gate_cluster]:
            defects.append(
                f"job '{name}' runs different commands than its GitLab"
                f" template: {gate_cluster} vs {gate_template}"
            )
        template_needs = set(_needs(gitlab_jobs[name]))
        cluster_needs = set(_needs(cluster_jobs[name]))
        if name == "docker-promote":
            if set(cluster_needs) != {"analysis", "supply-chain"}:
                defects.append(
                    f"docker-promote must need the two workflow units, found {sorted(cluster_needs)}"
                )
            if not promote_producers <= set(cluster_jobs):
                defects.append("the promotion's evidence producers are not all declared")
            continue
        if cluster_needs != template_needs:
            defects.append(
                f"job '{name}' needs {sorted(cluster_needs)}, its template"
                f" needs {sorted(template_needs)}"
            )
    return defects


def _composite_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    allowed = {f"./.github/actions/{name}" for name in COMPOSITES}
    for name, path in COMPOSITES.items():
        if not path.is_file():
            defects.append(f"composite '{name}' is missing ({path})")
            continue
        doc = _doc(path)
        text = path.read_text(encoding="utf-8")
        for token in ("--fail-on", "--severity", "--exit-code", "SCAN_", "BLOCKING", "SEVERITY"):
            if token in text:
                defects.append(f"composite '{name}' carries gate policy: '{token}'")
        for step in (doc.get("runs") or {}).get("steps") or []:
            if _uses(step).startswith("./"):
                defects.append(f"composite '{name}' nests another local action")
    referenced = set()
    for doc in workflows:
        for job in (doc.get("jobs") or {}).values():
            for step in _steps(job):
                uses = _uses(step)
                if uses.startswith("./.github/actions/"):
                    referenced.add(uses)
                    if uses not in allowed:
                        defects.append(f"workflow references unknown composite '{uses}'")
    return defects


def _image_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    pinned = set(_pinned_images().values())
    for doc in workflows:
        for name, job in (doc.get("jobs") or {}).items():
            container = job.get("container")
            if isinstance(container, dict):
                ref = container.get("image")
                if ref not in pinned:
                    defects.append(f"job '{name}' runs an unpinned container image '{ref}'")
            for step in _steps(job):
                with_block = step.get("with") or {}
                if _uses(step).startswith("./.github/actions/image-run"):
                    ref = with_block.get("image")
                    if ref not in pinned:
                        defects.append(f"job '{name}' invokes an unpinned image '{ref}'")
    return defects


def _permission_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    for doc in workflows:
        text = _doc_name(doc)
        for job_name, job in (doc.get("jobs") or {}).items():
            granted = job.get("permissions")
            if granted is None:
                continue
            expected = {"contents": "read", **_JOB_PERMISSION_EXCEPTIONS.get(job_name, {})}
            if job_name not in _JOB_PERMISSION_EXCEPTIONS and granted != {"contents": "read"}:
                defects.append(
                    f"job '{job_name}' grants {granted}: only contents: read"
                    " (and the documented registry exceptions) is permitted"
                )
            elif granted != expected:
                defects.append(
                    f"job '{job_name}' grants {granted}, expected {expected}"
                )
        if "${{ secrets." in str(doc):
            defects.append(f"{text} references a repository secret")
    return defects


def _doc_name(doc: dict) -> str:
    return str(doc.get("name") or "")


def _handoff_defects(workflows: list[dict]) -> list[str]:
    """The run-scoped handoff artifacts (design D5, amended by the
    measured platform fact): every producer publishes its handoff with the
    one-day retention (the database transport with the hidden-files flag),
    every consumer downloads by name, and no same-run cache entry carries
    a handoff — the cache service only serves the next run."""
    defects: list[str] = []
    jobs: dict[str, dict] = {}
    for doc in workflows:
        jobs.update(doc.get("jobs") or {})
    for handoff, paths in HANDOFF_UPLOADS.items():
        producer = HANDOFF_PRODUCERS[handoff]
        producer_job = jobs.get(producer)
        if producer_job is None:
            defects.append(f"handoff '{handoff}': producer job '{producer}' is missing")
            continue
        publishes = [
            step
            for step in _steps(producer_job)
            if (
                _uses(step).startswith("actions/upload-artifact@")
                or _uses(step).startswith("./.github/actions/publish")
            )
            and str((step.get("with") or {}).get("name") or "") == handoff
        ]
        if len(publishes) != 1:
            defects.append(
                f"handoff '{handoff}': producer '{producer}' publishes {len(publishes)} artifacts"
            )
            continue
        with_block = publishes[0].get("with") or {}
        published = _paths(with_block.get("path"))
        if sorted(published) != sorted(paths):
            defects.append(
                f"handoff '{handoff}': the artifact carries {sorted(published)},"
                f" expected {sorted(paths)}"
            )
        if _retention(publishes[0]) != "1":
            defects.append(
                f"handoff '{handoff}': the one-day retention floor is not declared"
            )
        if handoff == "grype-db" and str((publishes[0].get("with") or {}).get("include-hidden")) != "true":
            defects.append("handoff 'grype-db': the hidden-files flag is not declared")
        consumers = HANDOFF_CONSUMERS.get(handoff) or [
            name
            for name, job in jobs.items()
            if name != producer and producer in _needs(job)
        ]
        for consumer in consumers:
            downloads = [
                step
                for step in _steps(jobs[consumer])
                if (
                    _uses(step).startswith("actions/download-artifact@")
                    or _uses(step).startswith("./.github/actions/fetch")
                )
                and str((step.get("with") or {}).get("name") or "") == handoff
            ]
            if not downloads:
                defects.append(
                    f"handoff '{handoff}': consumer '{consumer}' downloads nothing"
                )
    for doc in workflows:
        for job_name, job in (doc.get("jobs") or {}).items():
            for step in _steps(job):
                key = str((step.get("with") or {}).get("key") or "")
                if (
                    _uses(step).startswith(("actions/cache@", "actions/cache/save@", "actions/cache/restore@"))
                    and "handoff-" in key
                ):
                    defects.append(
                        f"job '{job_name}' carries a same-run cache handoff"
                        " ('handoff-…') — the platform serves a saved entry"
                        " only to the next run; handoffs ride artifacts"
                    )
    return defects


def _classification_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    classes = _classification()
    uploaded: set[str] = set()
    for doc in workflows:
        for job_name, job in (doc.get("jobs") or {}).items():
            for step in _steps(job):
                if _uses(step).startswith("actions/upload-artifact@") or _uses(
                    step
                ).startswith("./.github/actions/publish"):
                    with_block = step.get("with") or {}
                    name = str(with_block.get("name") or "")
                    uploaded.add(name)
                    if name not in {identity for identity, _ in classes}:
                        defects.append(
                            f"job '{job_name}' uploads '{name}', classified"
                            " in no ci/common/transient-artifacts.list line"
                        )
                        continue
                    artifact_class = next(
                        artifact_class
                        for (identity, _), artifact_class in classes.items()
                        if identity == name
                    )
                    retention = _retention(step)
                    if artifact_class != EVIDENCE_CLASS:
                        if retention != "1":
                            defects.append(
                                f"job '{job_name}' uploads the transient"
                                f" '{name}' without the one-day floor"
                            )
                    elif retention is not None:
                        defects.append(
                            f"job '{job_name}' declares a retention override on '{name}'"
                        )
                    paths = _paths(with_block.get("path"))
                    expected = EVIDENCE_UPLOADS.get(name)
                    if expected is not None and sorted(paths) != sorted(expected):
                        defects.append(
                            f"upload '{name}' carries {sorted(paths)}, expected {sorted(expected)}"
                        )
    return defects


def _pinned_action_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    pattern = re.compile(r"[^@]+@[0-9a-f]{40}$")
    for doc in workflows:
        for job in (doc.get("jobs") or {}).values():
            for step in _steps(job):
                uses = _uses(step)
                if not uses or uses.startswith("./"):
                    continue
                if not pattern.fullmatch(uses):
                    defects.append(f"action not pinned by full SHA: '{uses}'")
    return defects


def _promotion_defects(caller: dict) -> list[str]:
    defects: list[str] = []
    jobs = caller.get("jobs") or {}
    promote = jobs.get("docker-promote")
    if promote is None:
        defects.append("the caller declares no docker-promote job")
        return defects
    downloads = {
        str((step.get("with") or {}).get("name") or "")
        for step in _steps(promote)
        if _uses(step).startswith("actions/download-artifact@")
        or _uses(step).startswith("./.github/actions/fetch")
    }
    missing = sorted(PROMOTION_DOWNLOADS - downloads)
    if missing:
        defects.append(f"promotion downloads undeclared evidence: {missing}")
    extras = sorted(downloads - PROMOTION_DOWNLOADS)
    if extras:
        defects.append(f"promotion downloads non-evidence artifacts: {extras}")
    scripts = " ".join(_call_scripts(promote))
    if "ci/common/wrappers/run-docker-promote.sh" not in scripts:
        defects.append("the promotion does not run the committed audit wrapper")
    return defects


def _prefetch_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    jobs: dict[str, dict] = {}
    for doc in workflows:
        jobs.update(doc.get("jobs") or {})
    if sum(1 for name in jobs if name == "grype-db") != 1:
        defects.append("the prefetch is not declared exactly once")
    for consumer in ("sca-prepare", "supply-chain-vex-prepare"):
        if consumer in jobs and "grype-db" not in _needs(jobs[consumer]):
            defects.append(f"'{consumer}' does not need the run's single prefetch")
    for consumer in ("sca", "supply-chain-vex"):
        if consumer in jobs:
            needs = set(_needs(jobs[consumer]))
            if not {"grype-db", f"{consumer.split('-')[0]}-prepare" if consumer == "sca" else "supply-chain-vex-prepare"} <= needs:
                defects.append(f"'{consumer}' needs its preparation and the prefetch")
    return defects


def _baseline_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    for doc in workflows:
        for name, job in (doc.get("jobs") or {}).items():
            if not name.endswith("-prepare") or name in ("sca-prepare",):
                continue
            if name not in ("secrets-prepare", "sast-prepare"):
                continue
            baseline = (job.get("env") or {}).get("BASELINE_COMMIT")
            if baseline != "${{ github.event.pull_request.base.sha }}":
                defects.append(
                    f"preparation '{name}' declares no diff-base variable"
                )
    return defects


def _sast_cache_defects(workflows: list[dict]) -> list[str]:
    defects: list[str] = []
    jobs: dict[str, dict] = {}
    for doc in workflows:
        jobs.update(doc.get("jobs") or {})
    sast = jobs.get("sast") or {}
    entries = [
        step
        for step in _steps(sast)
        if _uses(step).startswith("actions/cache@")
        and "ci/common/semgrep/semgrep-rules.list" in str((step.get("with") or {}).get("key") or "")
    ]
    if not entries:
        defects.append("the sast job declares no rule-set cache keyed on the pin")
        return defects
    paths = _paths((entries[0].get("with") or {}).get("path"))
    if sorted(paths) != [".semgrep-cache"]:
        defects.append(f"the rule-set cache carries {sorted(paths)}")
    return defects


# --- the committed files ------------------------------------------------------


def _all_docs() -> tuple[dict, list[dict]]:
    caller = _doc(CALLER)
    clusters = [_doc(cluster) for cluster in CLUSTERS]
    return caller, clusters


def test_the_caller_composes_one_run() -> None:
    caller, clusters = _all_docs()
    assert _composition_defects(caller, clusters) == []


def test_the_union_is_job_for_job_the_gitlab_templates() -> None:
    caller, clusters = _all_docs()
    assert _union_defects(caller, clusters) == []


def test_the_composites_hold_no_policy_and_are_the_only_locals() -> None:
    caller, clusters = _all_docs()
    defects = _composite_defects([caller, *clusters])
    assert defects == []


def test_every_image_reference_is_the_pinned_entry() -> None:
    caller, clusters = _all_docs()
    assert _image_defects([caller, *clusters]) == []


def test_least_privilege_and_no_repository_secret() -> None:
    caller, clusters = _all_docs()
    assert _permission_defects([caller, *clusters]) == []


def test_every_handoff_rides_a_run_scoped_artifact() -> None:
    caller, clusters = _all_docs()
    assert _handoff_defects([caller, *clusters]) == []


def test_the_uploads_are_exactly_the_classified_evidence() -> None:
    caller, clusters = _all_docs()
    assert _classification_defects([caller, *clusters]) == []


def test_every_external_action_is_pinned_by_full_sha() -> None:
    caller, clusters = _all_docs()
    assert _pinned_action_defects([caller, *clusters]) == []


def test_the_promotion_downloads_the_audited_evidence_by_name() -> None:
    caller, _ = _all_docs()
    assert _promotion_defects(caller) == []


def test_the_prefetch_is_declared_once_and_needed() -> None:
    _, clusters = _all_docs()
    assert _prefetch_defects(clusters) == []


def test_the_diff_scoped_preparations_declare_the_baseline() -> None:
    _, clusters = _all_docs()
    assert _baseline_defects(clusters) == []


def test_the_sast_job_caches_the_rule_set_keyed_on_the_pin() -> None:
    _, clusters = _all_docs()
    assert _sast_cache_defects(clusters) == []


def test_a_sast_job_missing_its_rule_set_cache_is_refused() -> None:
    """The deliberate bad sample: the sast job stripped of its rule-set
    cache step fails the check — an unchanged pin must skip the rules
    download and the re-filter."""
    _, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    jobs = dict(mutated[0].get("jobs") or {})
    job = dict(jobs["sast"])
    job["steps"] = [
        step
        for step in job["steps"]
        if not _uses(step).startswith("actions/cache@")
    ]
    jobs["sast"] = job
    mutated[0]["jobs"] = jobs
    defects = _sast_cache_defects(mutated)
    assert any("rule-set cache" in defect for defect in defects), defects


def test_the_digest_evidence_is_published_even_on_failure() -> None:
    caller, clusters = _all_docs()
    jobs: dict[str, dict] = {}
    for doc in [caller, *clusters]:
        jobs.update(doc.get("jobs") or {})
    steps = _steps(jobs["docker-build"])
    publish = [
        step
        for step in steps
        if (
            _uses(step).startswith("actions/upload-artifact@")
            or _uses(step).startswith("./.github/actions/publish")
        )
        and (step.get("with") or {}).get("name") == "image-digest"
    ]
    assert len(publish) == 1
    assert publish[0].get("if") == "always()"
    assert (publish[0].get("with") or {}).get("if-no-files-found") == "error"


# --- the deliberately non-conforming samples ----------------------------------


def test_a_template_job_missing_from_the_union_is_refused() -> None:
    caller, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    for doc in mutated:
        jobs = dict(doc.get("jobs") or {})
        jobs.pop("gate-logic", None)
        doc["jobs"] = jobs
    defects = _union_defects(caller, mutated)
    assert any("gate-logic" in defect for defect in defects), defects


def test_a_duplicated_job_is_refused() -> None:
    caller, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    jobs = dict(mutated[0].get("jobs") or {})
    jobs["sca"] = dict(mutated[1]["jobs"]["sca"])
    mutated[0]["jobs"] = jobs
    defects = _union_defects(caller, mutated)
    assert any("two cluster files" in defect for defect in defects), defects


def test_an_inline_tool_flag_is_refused() -> None:
    caller, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    jobs = dict(mutated[1].get("jobs") or {})
    steps = list(jobs["sca"]["steps"])
    steps.append({"name": "Inline threshold", "run": "echo --fail-on critical"})
    jobs["sca"]["steps"] = steps
    mutated[1]["jobs"] = jobs
    defects = _union_defects(caller, mutated)
    assert any("'sca'" in defect for defect in defects), defects


def test_a_bare_tag_image_is_refused() -> None:
    _, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    jobs = dict(mutated[1].get("jobs") or {})
    job = dict(jobs["sca"])
    steps = list(job["steps"])
    for i, step in enumerate(steps):
        if _uses(step).startswith("./.github/actions/image-run"):
            with_block = dict(step["with"])
            with_block["image"] = "alpine:latest"
            steps[i] = {**step, "with": with_block}
    job["steps"] = steps
    jobs["sca"] = job
    mutated[1]["jobs"] = jobs
    defects = _image_defects(mutated)
    assert any("alpine:latest" in defect for defect in defects), defects


def test_a_permission_outside_the_exceptions_is_refused() -> None:
    caller, clusters = _all_docs()
    mutated = [dict(caller), *clusters]
    jobs = dict(mutated[1].get("jobs") or {})
    job = dict(jobs["sast"])
    job["permissions"] = {"contents": "read", "packages": "write"}
    jobs["sast"] = job
    mutated[1]["jobs"] = jobs
    defects = _permission_defects(mutated)
    assert any("'sast'" in defect for defect in defects), defects


def test_a_missing_baseline_variable_is_refused() -> None:
    _, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    jobs = dict(mutated[0].get("jobs") or {})
    job = dict(jobs["sast-prepare"])
    env = dict(job.get("env") or {})
    env.pop("BASELINE_COMMIT", None)
    job["env"] = env
    jobs["sast-prepare"] = job
    mutated[0]["jobs"] = jobs
    defects = _baseline_defects(mutated)
    assert any("sast-prepare" in defect for defect in defects), defects


def test_a_database_consumer_missing_its_prefetch_need_is_refused() -> None:
    _, clusters = _all_docs()
    mutated = [dict(doc) for doc in clusters]
    jobs = dict(mutated[1].get("jobs") or {})
    job = dict(jobs["sca-prepare"])
    job["needs"] = []
    jobs["sca-prepare"] = job
    mutated[1]["jobs"] = jobs
    defects = _prefetch_defects(mutated)
    assert any("sca-prepare" in defect for defect in defects), defects


def test_a_handoff_riding_a_cache_entry_is_refused() -> None:
    """The bad sample inverted by the measured platform fact: a same-run
    cache handoff is refused — the cache service only serves the next
    run, so the handoffs ride run-scoped artifacts."""
    caller, clusters = _all_docs()
    mutated = [dict(caller), *clusters]
    jobs = dict(mutated[2].get("jobs") or {})
    job = dict(jobs["sca-prepare"])
    steps = list(job["steps"])
    steps.append(
        {
            "name": "Save the contract as this run's handoff entry",
            "uses": f"actions/cache/save@{CACHE_SHA}",
            "with": {"key": "handoff-sca-run-${{ github.run_id }}", "path": "reports/sca.env"},
        }
    )
    job["steps"] = steps
    jobs["sca-prepare"] = job
    mutated[2]["jobs"] = jobs
    defects = _handoff_defects(mutated)
    assert any("same-run cache handoff" in defect for defect in defects), defects


def test_a_handoff_without_the_one_day_retention_is_refused() -> None:
    caller, clusters = _all_docs()
    mutated = [dict(caller), *clusters]
    jobs = dict(mutated[2].get("jobs") or {})
    job = dict(jobs["sca-prepare"])
    steps = list(job["steps"])
    for i, step in enumerate(steps):
        if (
            _uses(step).startswith("./.github/actions/publish")
            and (step.get("with") or {}).get("name") == "sca-contract"
        ):
            with_block = dict(step["with"])
            with_block.pop("retention", None)
            steps[i] = {**step, "with": with_block}
    job["steps"] = steps
    jobs["sca-prepare"] = job
    mutated[2]["jobs"] = jobs
    defects = _handoff_defects(mutated)
    assert any("one-day retention" in defect for defect in defects), defects


def test_a_consumer_missing_its_handoff_download_is_refused() -> None:
    """The bad sample: a consumer stripped of its by-name download fails
    the check naming the handoff — the load would fail closed at run
    time, and the suite refuses it before the run."""
    caller, clusters = _all_docs()
    mutated = [dict(caller), *clusters]
    jobs = dict(mutated[2].get("jobs") or {})
    job = dict(jobs["sca"])
    job["steps"] = [
        step
        for step in job["steps"]
        if not (
            _uses(step).startswith("./.github/actions/fetch")
            and (step.get("with") or {}).get("name") == "sca-contract"
        )
    ]
    jobs["sca"] = job
    mutated[2]["jobs"] = jobs
    defects = _handoff_defects(mutated)
    assert any("'sca' downloads nothing" in defect for defect in defects), defects


def test_a_missing_promotion_download_is_refused() -> None:
    caller, _ = _all_docs()
    mutated = [dict(caller)]
    jobs = dict(mutated[0].get("jobs") or {})
    job = dict(jobs["docker-promote"])
    steps = [
        step
        for step in job["steps"]
        if not (
            _uses(step).startswith("./.github/actions/fetch")
            and (step.get("with") or {}).get("name") == "cosign-bundles"
        )
    ]
    job["steps"] = steps
    jobs["docker-promote"] = job
    mutated[0]["jobs"] = jobs
    defects = _promotion_defects(mutated[0])
    assert any("cosign-bundles" in defect for defect in defects), defects


def test_a_composite_carrying_gate_policy_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """The bad sample: a composite whose text carries a gate flag fails
    the same check that judges the committed composites."""
    text = COMPOSITES["image-run"].read_text(encoding="utf-8")
    assert "--fail-on" not in text
    mutated = tmp_path / "action.yml"
    mutated.write_text(text + "\n# --fail-on high\n", encoding="utf-8")
    monkeypatch.setitem(COMPOSITES, "image-run", mutated)
    defects = _composite_defects([_doc(CALLER)])
    assert any("gate policy" in defect for defect in defects), defects
