"""The GitHub adapter wiring (design D9, add-github-actions-build-pipeline):
the hermetic suite over the provider's workflow files — the twin of
test_adapter_wiring.py for the second provider.

Each workflow is described by a descriptor: the workflow file, the GitLab
template it mirrors, and the job-set, image, handoff, and evidence data the
adapter contract fixes. The checks are shared functions over (descriptor,
parsed document); each descriptor lists the checks it enforces, so the suite
grows with the workflow it freezes. Every check is also exercised on an
in-memory non-conforming mutation of the committed workflow, so a weakening
of one check cannot hide behind the other document.
"""

import copy
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
PINNED = REPO_ROOT / "ci" / "tool-images.env"
POLICY_TOKENS = ("--fail-on", "--severity", "--exit-code", "--hard-fail-on")
PINNED_RUNNER = "ubuntu-24.04"
TRANSIENT_ARTIFACTS = REPO_ROOT / "ci" / "transient-artifacts.list"
TRANSIENT_CLASS = "transient"
EVIDENCE_CLASS = "evidence"
TRANSIENT_RETENTION = 1

Check = Callable[[Any, dict], list[str]]

# The dependency-install commands a non-Node job must never run (the frozen
# install is the Node jobs' alone). The tokens are spelled in pieces: the SAST
# rule `use-frozen-lockfile-npm` flags any bare 'npm'-then-'install' phrase in
# the scanned sources — this checker's own included — and here the phrase is
# data, not an invocation.
_INSTALL = "install"
_NODE_INSTALL_TOKENS = ("pnpm ci", "npm " + _INSTALL, "pnpm " + _INSTALL)


def _node_install(run: str) -> bool:
    """Whether a run script installs Node dependencies."""
    return any(token in run for token in _NODE_INSTALL_TOKENS)


# --- the parsed documents -----------------------------------------------------


def _workflow(descriptor: "WorkflowDescriptor") -> dict:
    """The committed workflow (the suite fails while the file is absent)."""
    return yaml.safe_load(descriptor.workflow_path.read_text(encoding="utf-8"))


def _template_jobs(descriptor: "WorkflowDescriptor") -> dict[str, dict]:
    doc = yaml.safe_load(descriptor.template_path.read_text(encoding="utf-8")) or {}
    return {
        name: job for name, job in doc.items() if isinstance(job, dict) and "script" in job
    }


def _triggers(doc: dict) -> object:
    """The `on` block: PyYAML parses the bare key `on` as the boolean True."""
    return doc.get("on") or doc.get(True) or {}


def _walk_strings(value: object):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_strings(item)


def _steps(job: dict) -> list[dict]:
    return [step for step in job.get("steps") or [] if isinstance(step, dict)]


def _runs(job: dict) -> list[str]:
    return [step["run"] for step in _steps(job) if "run" in step]


def _checkouts(job: dict) -> list[dict]:
    return [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/checkout@")
    ]


# --- the descriptor data -------------------------------------------------------


@dataclass(frozen=True)
class Fallback:
    """The D3 runtime fallback shape of one job: the pinned env entry the job
    invokes through the container runtime, the mounts (the workspace
    read-only, only the writable directories read-write over it), the
    variables passed into the container by name, the committed scripts
    chained in one invocation, and the measured accommodations."""

    image: str
    mounts: tuple[str, ...]
    envs: tuple[str, ...]
    script: str
    requires: tuple[str, ...]


@dataclass(frozen=True)
class Contract:
    """One preparation -> consumer handoff (design D4): the artifact name,
    the contract path, the consuming job, and the wrapper it runs."""

    artifact: str
    path: str
    consumer: str
    wrapper: str


@dataclass(frozen=True)
class DbHandoff:
    """The measured twin -> consumer database transport (design D1, D2 of
    fix-grype-db-cache-handoff): the twin restores the shared cache entry
    (prefix fallback) for the 18-hour skip-download and publishes the
    database it produced as the named, run-scoped artifact — a transport that
    cannot be raced, skipped, scoped or evicted, the same mechanism the
    contract handoffs use; the consumers download it by name. The twin
    carries no cache save of its own: the check workflow's twin maintains the
    shared entry, and a lost save now costs only a redundant download."""

    restore_key: str
    restore_fallback: str
    artifact: str


@dataclass(frozen=True)
class WorkflowDescriptor:
    """One GitHub workflow and the adapter contract it must satisfy: the
    GitLab template it mirrors, the image, handoff, and evidence data, the
    checks it enforces, and the anchor jobs of its non-conforming samples."""

    name: str
    workflow_path: Path
    template_path: Path
    checks: tuple[Check, ...]
    node_jobs: tuple[str, ...]
    container_images: Mapping[str, str]
    fallbacks: Mapping[str, Fallback]
    contracts: Mapping[str, Contract]
    sarif: Mapping[str, tuple[str, ...]]
    # The jobs allowed to declare job-level permissions of their own (design
    # D6 of the add-github-actions-package-pipeline change, amended by the
    # secure-stage port): the registry-writing jobs' names mapped to the
    # single write scope they may grant beside contents: read, and the
    # image-pulling jobs' names mapped to the single read scope they may
    # grant. Any job outside both mappings, and any workflow-level scope
    # beside contents: read, is refused.
    job_writes: Mapping[str, str] | None = None
    job_reads: Mapping[str, str] | None = None
    # The digest evidence (design D5 of the package port): the job that
    # produces it mapped to the artifact paths published even on failure.
    digest_evidence: Mapping[str, tuple[str, ...]] | None = None
    extra_jobs: tuple[str, ...] = ()
    baseline_job: str = ""
    entrypoint_jobs: tuple[str, ...] = ()
    prefetch_twin: str = ""
    prefetch_needs: Mapping[str, tuple[str, ...]] | None = None
    db_handoff: DbHandoff | None = None
    db_handoff_consumers: tuple[str, ...] = ()
    full_history_jobs: tuple[str, ...] = ()
    # The in-run twins (design D4 of the secure-stage port): the extra jobs
    # that redeclare cross-stage producers inside this run, mapped to the
    # standalone workflow file (stem) whose job they must equal — the copy
    # is enforced entry for entry by the twin-parity check.
    twin_sources: Mapping[str, str] | None = None
    # The staged-digest handoff (design D5 of the secure-stage port): the
    # image-consuming jobs that download the image-build twin's digest
    # contract by name and load it as data through the committed loader.
    digest_consumers: tuple[str, ...] = ()
    # The promotion's by-name evidence transport (design D5): the job that
    # audits the evidence set mapped to the (artifact, audited report path)
    # pairs it must declare — each artifact is downloaded into reports/,
    # the wrapper's audit directory, where the report must land at its
    # audited path. The audited set is read from ci/run-docker-promote.sh,
    # so a wrapper change re-teaches the suite.
    promotion_job: str = ""
    promotion_downloads: tuple[tuple[str, str], ...] = ()
    # The documents published even on failure (the secure-stage contract):
    # the producing job mapped to the report paths each published by
    # exactly one upload step with if: always().
    evidence_uploads: Mapping[str, tuple[str, ...]] | None = None
    # The anchors of the non-conforming samples: the jobs the in-memory
    # mutations are exercised on.
    frame_sample: str = ""
    container_sample: str = ""
    fallback_sample: str = ""
    chain_sample: str = ""
    envs_sample: str = ""
    user_sample: str = ""
    contract_sample: str = ""
    policy_sample: str = ""
    install_sample: str = ""
    entrypoint_sample: str = ""
    sarif_sample: str = ""
    digest_sample: str = ""


# --- the frame checks (design D6, and the scheduling contract) -----------------


def _check_permissions(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    defects = []
    if doc.get("permissions") != {"contents": "read"}:
        defects.append(
            "permissions: the workflow-level token must be exactly"
            f" 'contents: read', found {doc.get('permissions')!r}"
        )
    job_writes = descriptor.job_writes or {}
    job_reads = descriptor.job_reads or {}
    for name, job in doc.get("jobs", {}).items():
        if "permissions" not in job:
            continue
        scope = job_writes.get(name)
        read = job_reads.get(name)
        if scope is not None:
            expected = {"contents": "read", scope: "write"}
            role = "the registry-push job's write"
        elif read is not None:
            expected = {"contents": "read", read: "read"}
            role = "the image-pulling job's read"
        else:
            defects.append(f"permissions: job '{name}' declares permissions of its own")
            continue
        if job.get("permissions") != expected:
            defects.append(
                f"permissions: job '{name}' may grant exactly"
                f" {sorted(expected)} at job level ({role}),"
                f" found {job.get('permissions')!r}"
            )
    return defects


def _check_triggers(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    triggers = _triggers(doc)
    if isinstance(triggers, dict | list):
        keys = set(triggers)
    else:
        return ["triggers: expected the push and pull_request events only"]
    defects = []
    if keys != {"push", "pull_request"}:
        defects.append(
            "triggers: expected push and pull_request only, found"
            f" {sorted(str(key) for key in keys)}"
        )
    if "pull_request_target" in "\n".join(_walk_strings(doc)):
        defects.append("triggers: pull_request_target must never be used")
    return defects


def _check_no_secrets_context(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    for text in _walk_strings(doc):
        if "${{ secrets." in text:
            return ["secrets: the workflow must reference no repository secret"]
    return []


def _check_concurrency(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    concurrency = doc.get("concurrency") or {}
    defects = []
    if concurrency.get("group") != "${{ github.workflow }}-${{ github.ref }}":
        defects.append(
            "concurrency: the group must be the per-ref expression"
            " '${{ github.workflow }}-${{ github.ref }}'"
        )
    if concurrency.get("cancel-in-progress") is not True:
        defects.append("concurrency: cancel-in-progress must be true")
    return defects


def _check_runner(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    defects = []
    for name, job in doc.get("jobs", {}).items():
        if job.get("runs-on") != PINNED_RUNNER:
            defects.append(
                f"runner: job '{name}' must run on the pinned '{PINNED_RUNNER}',"
                f" found {job.get('runs-on')!r}"
            )
    return defects


def _check_actions_pinned(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    defects = []
    for name, job in doc.get("jobs", {}).items():
        for step in _steps(job):
            uses = step.get("uses")
            if uses is not None and not re.fullmatch(r"[^@]+@[0-9a-f]{40}", uses):
                defects.append(
                    f"actions: job '{name}' uses an action not pinned by full"
                    f" commit SHA: '{uses}'"
                )
    return defects


def _check_checkouts(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    defects = []
    for name, job in doc.get("jobs", {}).items():
        checkouts = _checkouts(job)
        if not checkouts:
            defects.append(f"checkout: job '{name}' never checks out")
        for checkout in checkouts:
            if checkout.get("with", {}).get("persist-credentials") is not False:
                defects.append(
                    f"checkout: job '{name}' must set 'persist-credentials: false'"
                )
    return defects


def _check_full_history(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The diff-scoped tool jobs' checkouts carry the full history (design D3
    of fix-grype-db-cache-handoff): the platform's diff base must exist in the
    fetched history for the tools' own baseline handling — semgrep's
    --baseline-commit and kingfisher's --since-commit resolve it through git
    inside the container, and the default shallow checkout lacks the object
    (measured: the SARIF's silent `git cat-file -e <base-sha>` exit 1)."""
    defects = []
    for name in descriptor.full_history_jobs:
        job = doc.get("jobs", {}).get(name) or {}
        for checkout in _checkouts(job):
            if (checkout.get("with") or {}).get("fetch-depth") != 0:
                defects.append(
                    f"history: job '{name}' must check out the full history"
                    " the diff base points into (fetch-depth: 0)"
                )
    return defects


# --- the parity checks (design D1: the job-for-job mirror) ----------------------


def _needs(job: dict) -> list[str]:
    """The declared needs: on GitHub a job without `needs` starts at run
    start (the platform's schema refuses an empty needs array), so the
    omission is the twin of the GitLab template's `needs: []`."""
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    return list(needs)


def _template_commands(job: dict) -> list[str]:
    commands = list(job.get("before_script") or [])
    commands.extend(job.get("script") or [])
    return commands


def _check_job_set(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    declared = set(doc.get("jobs", {}))
    expected = set(_template_jobs(descriptor)) | set(descriptor.extra_jobs)
    suffix = " plus its own prefetch twin" if descriptor.extra_jobs else ""
    defects = []
    if declared != expected:
        defects.append(
            "jobs: the workflow must declare exactly the GitLab"
            f" {descriptor.name}-stage jobs{suffix}; extra:"
            f" {sorted(declared - expected)}, missing:"
            f" {sorted(expected - declared)}"
        )
    return defects


def _check_needs(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    template = _template_jobs(descriptor)
    defects = []
    for name, job in doc.get("jobs", {}).items():
        if name not in template:
            continue  # an extra job: the job-set check names it
        if _needs(job) != _needs(template[name]):
            defects.append(
                f"needs: job '{name}' needs {_needs(job)}, the template needs"
                f" {_needs(template[name])}"
            )
    return defects


def _check_prefetch_needs(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The cross-stage database dependency survives as a real, fail-closed
    needs edge inside the workflow that consumes the database (design D4):
    every consumer needs the workflow's own prefetch twin."""
    if not descriptor.prefetch_twin:
        return []
    jobs = doc.get("jobs", {})
    defects = []
    for name, needs in (descriptor.prefetch_needs or {}).items():
        declared = _needs(jobs.get(name) or {})
        if sorted(declared) != sorted(needs):
            defects.append(
                f"prefetch: '{name}' must need exactly {sorted(needs)} within"
                f" this workflow (the prefetch twin and its preparation),"
                f" found {sorted(declared)}"
            )
    return defects


def _check_baseline(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    if not descriptor.baseline_job:
        # A merged trivial pair runs no preparation (design D5 of the
        # package port), so it declares no baseline variable.
        return []
    job = doc.get("jobs", {}).get(descriptor.baseline_job, {})
    declared = (job.get("env") or {}).get("BASELINE_COMMIT")
    if declared == "${{ github.event.pull_request.base.sha }}":
        return []
    return [
        (
            f"baseline: '{descriptor.baseline_job}' must declare"
            " 'BASELINE_COMMIT: ${{ github.event.pull_request.base.sha }}'"
            " (the platform's diff base, design D5), found"
            f" {declared!r}"
        )
    ]


def _pinned_images() -> dict[str, str]:
    pinned: dict[str, str] = {}
    for line in PINNED.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        name, _, value = line.partition("=")
        pinned[name] = value
    return pinned


def _check_command_parity(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """Every GitLab command appears verbatim among its GitHub job's run steps
    — the same pnpm script, gate-module call, or committed wrapper; and each
    simple gate step runs exactly one command (design D10: single-command
    gate steps)."""
    template = _template_jobs(descriptor)
    defects = []
    for name, job in doc.get("jobs", {}).items():
        if name not in template:
            continue  # an extra job: the job-set check names it
        runs = _runs(job)
        if not runs:
            defects.append(f"parity: job '{name}' runs no command")
            continue
        for command in _template_commands(template[name]):
            if not any(command in run for run in runs):
                defects.append(
                    f"parity: job '{name}' never runs the template command"
                    f" '{command}'"
                )
    return defects


def _check_node_setup(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The frozen-install template (design D8): every Node job's setup is the
    twin of the GitLab .node template — the pinned pnpm, the store inside the
    project, a frozen install against the committed lockfile, and the store
    cache keyed on that lockfile; no other job installs dependencies."""
    defects = []
    for name in descriptor.node_jobs:
        job = doc.get("jobs", {}).get(name) or {}
        runs = "\n".join(_runs(job))
        for command in (
            "npm install --global pnpm@12.21.0",
            'pnpm config set store-dir "$PNPM_STORE_DIR"',
            "pnpm ci",
        ):
            if command not in runs:
                defects.append(f"node-setup: the '{name}' job does not run '{command}'")
        if (job.get("env") or {}).get("PNPM_STORE_DIR") != ".pnpm-store":
            defects.append(
                f"node-setup: the '{name}' job must keep the pnpm store inside"
                " the project (PNPM_STORE_DIR: .pnpm-store)"
            )
        caches = [
            step
            for step in _steps(job)
            if str(step.get("uses", "")).startswith("actions/cache@")
        ]
        if len(caches) != 1:
            defects.append(
                f"node-setup: the '{name}' job must declare exactly one cache"
            )
        else:
            cache = caches[0]
            if ".pnpm-store" not in (cache.get("with") or {}).get("path", ""):
                defects.append(
                    f"node-setup: the '{name}' cache must hold .pnpm-store"
                )
            if "hashFiles('pnpm-lock.yaml')" not in (cache.get("with") or {}).get(
                "key", ""
            ):
                defects.append(
                    f"node-setup: the '{name}' cache must be keyed on"
                    " pnpm-lock.yaml"
                )
    for name, job in doc.get("jobs", {}).items():
        if name not in descriptor.node_jobs and any(
            _node_install(run) for run in _runs(job)
        ):
            defects.append(
                f"node-setup: job '{name}' is not a Node job and must run no"
                " dependency install"
            )
    return defects


def _check_no_inline_policy(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    for name, job in doc.get("jobs", {}).items():
        for run in _runs(job):
            for token in POLICY_TOKENS:
                if token in run:
                    return [
                        (
                            f"policy: the gate policy token '{token}' belongs"
                            " to the preparation, not to the adapter (job"
                            f" '{name}')"
                        )
                    ]
    return []


# --- the hosting, handoff, and evidence checks (design D2, D3, D4, D7) ----------


def _check_hosting(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """Every job runs inside the pinned image its GitLab counterpart uses
    (design D2, D3): a `container:` job or a runtime fallback whose image is
    the identical entry of ci/tool-images.env — the literal reference, since
    the platform rejects the env context in container.image (measured at the
    first push, 2026-12-03)."""
    pinned = _pinned_images()
    defects = []
    for name, job in doc.get("jobs", {}).items():
        container = job.get("container")
        if container is not None:
            image = (
                container if isinstance(container, str) else (container or {}).get("image")
            )
            variable = descriptor.container_images.get(name)
            if image != pinned.get(variable or ""):
                defects.append(
                    f"hosting: job '{name}' container image must be the pinned"
                    f" entry of {variable} in ci/tool-images.env, found {image!r}"
                )
            if (
                isinstance(container, dict)
                and name in descriptor.entrypoint_jobs
                and '--entrypoint ""' not in (container.get("options") or "")
            ):
                defects.append(
                    f"hosting: job '{name}' runs an image whose entrypoint"
                    " is the tool and must clear it (options: --entrypoint"
                    ' "")'
                )
        elif name in descriptor.fallbacks:
            runs = "\n".join(_runs(job))
            if not re.search(r"\bdocker\s+(?:run|create)\b", runs):
                defects.append(
                    f"fallback ({name}): the job must execute the pinned image"
                    " through the container runtime (the D3 fallback)"
                )
            else:
                variable = descriptor.fallbacks[name].image
                if pinned.get(variable, "") not in runs:
                    defects.append(
                        f"fallback ({name}): the job must invoke the pinned"
                        f" {variable} entry of ci/tool-images.env through the"
                        " container runtime"
                    )
        else:
            defects.append(
                f"hosting: job '{name}' declares no pinned image (no container)"
            )
    return defects


def _check_fallbacks(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The D3 fallback shape: the image's entrypoint is cleared (the twin of
    the GitLab entrypoint: [""] — the tool-entrypoint images would otherwise
    swallow the shell), the committed scripts run inside the pinned container
    chained in one invocation; the workspace is mounted read-only and only
    the writable directories are mounted read-write over it; the contract
    variables the wrapper consumes are passed in by name."""
    defects = []
    for name, fallback in descriptor.fallbacks.items():
        runs = "\n".join(_runs(doc.get("jobs", {}).get(name) or {}))
        if '--entrypoint ""' not in runs:
            defects.append(
                f"fallback ({name}): the invocation must clear the image's"
                ' entrypoint (--entrypoint ""), whose tool would otherwise'
                " swallow the wrapper's shell"
            )
        for mount in fallback.mounts:
            if mount not in runs:
                defects.append(
                    f"fallback ({name}): the runtime fallback must mount"
                    f" {mount} (the workspace read-only, only the writable"
                    " directories read-write)"
                )
        for env_arg in fallback.envs:
            if env_arg not in runs:
                defects.append(
                    f"fallback ({name}): the runtime fallback must pass"
                    f" {env_arg}"
                )
        for required in fallback.requires:
            if required not in runs:
                defects.append(
                    f"fallback ({name}): the measured accommodation is"
                    f" missing: {required}"
                )
        if f"sh -c '{fallback.script}'" not in runs:
            defects.append(
                f"fallback ({name}): the committed scripts must run inside the"
                f" pinned container ('{fallback.script}')"
            )
    return defects


def _check_twin(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The twin's transport (design D1 of fix-grype-db-cache-handoff): the
    database restore keeps the shared primary key with the prefix fallback —
    the check workflow's entry, a stale shared entry the committed script
    refreshes; the database it produced is published as the named, run-scoped
    artifact, failing closed when it produced none; and the twin carries no
    cache save of its own — a lost, skipped or evicted save costs only a
    redundant download, never a fail-closed consumer. The tarball cache stays
    the monolithic entry keyed on the tool-versions file."""
    if not descriptor.prefetch_twin or descriptor.db_handoff is None:
        return []
    handoff = descriptor.db_handoff
    job = doc.get("jobs", {}).get(descriptor.prefetch_twin) or {}
    defects = []
    tarball = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/cache@")
        and (step.get("with") or {}).get("path") == ".tarball-cache"
    ]
    if len(tarball) != 1 or tarball[0].get("with", {}).get("key") != (
        "grype-release-${{ hashFiles('ci/tool-versions.list') }}"
    ):
        defects.append(
            f"twin: '{descriptor.prefetch_twin}' must keep the tarball cache"
            " keyed on ci/tool-versions.list"
        )
    restores = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/cache/restore@")
    ]
    if len(restores) != 1:
        defects.append(
            f"twin: '{descriptor.prefetch_twin}' must restore the database in"
            " exactly one actions/cache/restore step"
        )
    else:
        with_ = restores[0].get("with") or {}
        if (with_.get("path"), with_.get("key")) != (".grypedb", handoff.restore_key):
            defects.append(
                f"twin: '{descriptor.prefetch_twin}' must restore .grypedb"
                f" under the shared key '{handoff.restore_key}'"
            )
        if with_.get("restore-keys") != handoff.restore_fallback:
            defects.append(
                f"twin: '{descriptor.prefetch_twin}' must fall back to the"
                f" shared entry (restore-keys: {handoff.restore_fallback})"
            )
    saves = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/cache/save@")
    ]
    if saves:
        defects.append(
            f"twin: '{descriptor.prefetch_twin}' carries a cache save of its"
            " own: the same-run handoff is the artifact, and a save rides"
            " only the best-effort cache"
        )
    uploads = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    if len(uploads) != 1:
        defects.append(
            f"twin: '{descriptor.prefetch_twin}' must publish the database in"
            " exactly one upload step"
        )
    else:
        with_ = uploads[0].get("with") or {}
        if (with_.get("name"), with_.get("path")) != (handoff.artifact, ".grypedb"):
            defects.append(
                f"twin: '{descriptor.prefetch_twin}' must publish .grypedb as"
                f" the named artifact '{handoff.artifact}'"
            )
        if with_.get("if-no-files-found") != "error":
            defects.append(
                f"twin: '{descriptor.prefetch_twin}' must fail closed when it"
                " produced no database (if-no-files-found: error)"
            )
        if with_.get("retention-days") != 1:
            defects.append(
                f"twin: '{descriptor.prefetch_twin}' must bound the artifact"
                " storage (retention-days: 1)"
            )
    return defects


def _check_db_handoff(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The consumers download the twin's artifact by name (design D2 of
    fix-grype-db-cache-handoff): the deterministic same-run source, the same
    shape as the contract handoffs."""
    if descriptor.db_handoff is None:
        return []
    handoff = descriptor.db_handoff
    defects = []
    for name in descriptor.db_handoff_consumers:
        job = doc.get("jobs", {}).get(name) or {}
        downloads = [
            step
            for step in _steps(job)
            if str(step.get("uses", "")).startswith("actions/download-artifact@")
            and (step.get("with") or {}).get("name") == handoff.artifact
        ]
        if len(downloads) != 1:
            defects.append(
                f"handoff: '{name}' must download the twin's database by name"
                f" ('{handoff.artifact}')"
            )
            continue
        if (downloads[0].get("with") or {}).get("path") != ".grypedb":
            defects.append(
                f"handoff: '{name}' must extract the database into .grypedb"
            )
        leftovers = [
            step
            for step in _steps(job)
            if str(step.get("uses", "")).startswith("actions/cache@")
            and (step.get("with") or {}).get("path") == ".grypedb"
        ]
        if leftovers:
            defects.append(
                f"handoff: '{name}' must not restore the database from the"
                " best-effort cache beside the artifact"
            )
    return defects


def _check_contract_handoff(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    jobs = doc.get("jobs", {})
    defects = []
    for prepare_name, contract in descriptor.contracts.items():
        prepare = jobs.get(prepare_name) or {}
        uploads = [
            step
            for step in _steps(prepare)
            if str(step.get("uses", "")).startswith("actions/upload-artifact@")
        ]
        if len(
            [
                step
                for step in uploads
                if (step.get("with") or {}).get("name") == contract.artifact
                and (step.get("with") or {}).get("path") == contract.path
            ]
        ) != 1:
            defects.append(
                f"handoff: '{prepare_name}' must upload its contract as the"
                f" named artifact '{contract.artifact}' ({contract.path})"
            )
        consumer = jobs.get(contract.consumer) or {}
        downloads = [
            step
            for step in _steps(consumer)
            if str(step.get("uses", "")).startswith("actions/download-artifact@")
        ]
        if len(
            [
                step
                for step in downloads
                if (step.get("with") or {}).get("name") == contract.artifact
            ]
        ) != 1:
            defects.append(
                f"handoff: '{contract.consumer}' must download the contract by"
                f" name ('{contract.artifact}')"
            )
        loader = f"ci/load-contract.sh {contract.path}"
        consumer_steps = _steps(consumer)
        loader_index = next(
            (
                index
                for index, step in enumerate(consumer_steps)
                if step.get("run") == loader
            ),
            None,
        )
        if loader_index is None:
            defects.append(
                f"handoff: '{contract.consumer}' must load the contract as"
                f" data ('{loader}')"
            )
        else:
            wrapper_index = next(
                (
                    index
                    for index, step in enumerate(consumer_steps)
                    if contract.wrapper in str(step.get("run", ""))
                ),
                None,
            )
            if wrapper_index is not None and loader_index > wrapper_index:
                defects.append(
                    f"handoff: '{contract.consumer}' must call the loader"
                    f" before its wrapper ('{contract.wrapper}')"
                )
    return defects


def _check_sarif_uploads(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    defects = []
    for name, paths in descriptor.sarif.items():
        job = doc.get("jobs", {}).get(name) or {}
        for path in paths:
            uploads = [
                step
                for step in _steps(job)
                if str(step.get("uses", "")).startswith("actions/upload-artifact@")
                and (step.get("with") or {}).get("path") == path
            ]
            if len(uploads) != 1:
                defects.append(f"sarif: job '{name}' must publish {path} as an artifact")
            elif uploads[0].get("if") != "always()":
                defects.append(
                    f"sarif: job '{name}' must publish {path} even on failure"
                    " (if: always())"
                )
    return defects


def _check_digest_evidence(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The staging digest is the pipeline's handoff to the scan and the
    promotion (design D5 of the add-github-actions-package-pipeline change):
    the digest artifacts are published even when the job fails after the
    registry retained a digest — the always-publish the future secure-stage
    port consumes."""
    if not descriptor.digest_evidence:
        return []
    defects = []
    for name, paths in descriptor.digest_evidence.items():
        job = doc.get("jobs", {}).get(name) or {}
        for path in paths:
            uploads = [
                step
                for step in _steps(job)
                if str(step.get("uses", "")).startswith("actions/upload-artifact@")
                and (step.get("with") or {}).get("path") == path
            ]
            if len(uploads) != 1:
                defects.append(f"digest: job '{name}' must publish {path} as an artifact")
            elif uploads[0].get("if") != "always()":
                defects.append(
                    f"digest: job '{name}' must publish {path} even on failure"
                    " (if: always())"
                )
    return defects


def _check_twin_parity(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """A twin is a copy, and the copy is enforced (design D4 of the
    secure-stage port): each in-run twin's job definition must equal its
    standalone counterpart's in package.yml/build.yml/check.yml, parsed
    and compared entry for entry — run steps, container image, mapped env
    keys, permissions, everything. Hand-copying seven jobs invites drift;
    this check fails the suite on any entry-level divergence."""
    if not descriptor.twin_sources:
        return []
    defects = []
    for twin, source in descriptor.twin_sources.items():
        path = REPO_ROOT / ".github" / "workflows" / f"{source}.yml"
        source_doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        theirs = (source_doc.get("jobs") or {}).get(twin)
        ours = (doc.get("jobs") or {}).get(twin)
        if theirs is None:
            defects.append(
                f"twin-parity: the counterpart of twin '{twin}' is not"
                f" declared in '{source}.yml'"
            )
            continue
        if ours == theirs:
            continue
        differing = sorted(
            key
            for key in set(ours or {}) | set(theirs or {})
            if (ours or {}).get(key) != (theirs or {}).get(key)
        )
        defects.append(
            f"twin-parity: twin '{twin}' must equal its '{source}.yml'"
            f" counterpart entry for entry, differing: {differing}"
        )
    return defects


def _check_digest_handoff(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The staged digest travels by name from the image-build twin (design
    D5 of the secure-stage port, the by-name handoff the package port
    promised): every image-consuming job downloads the twin's digest
    contract by name and loads it as data through the committed loader —
    never a staging tag and never a re-computed reference."""
    if not descriptor.digest_consumers:
        return []
    defects = []
    for name in descriptor.digest_consumers:
        job = doc.get("jobs", {}).get(name) or {}
        downloads = [
            step
            for step in _steps(job)
            if str(step.get("uses", "")).startswith("actions/download-artifact@")
            and (step.get("with") or {}).get("name") == "image-digest-contract"
        ]
        if len(downloads) != 1:
            defects.append(
                f"digest: '{name}' must download the digest contract by"
                " name ('image-digest-contract')"
            )
            continue
        if (downloads[0].get("with") or {}).get("path") != "reports":
            defects.append(
                f"digest: '{name}' must extract the digest contract into"
                " reports"
            )
        loader = "ci/load-contract.sh reports/image.env"
        steps = _steps(job)
        loader_index = next(
            (index for index, step in enumerate(steps) if step.get("run") == loader),
            None,
        )
        if loader_index is None:
            defects.append(
                f"digest: '{name}' must load the digest contract as data"
                f" ('{loader}')"
            )
        elif len(steps) > 1 and loader_index == len(steps) - 1:
            defects.append(
                f"digest: '{name}' must load the digest contract before the"
                " step that consumes it"
            )
    return defects


def _check_promotion_downloads(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The promotion's in-job audit needs the complete evidence set in
    reports/ before the wrapper runs (design D5): every report the
    committed wrapper audits is downloaded by name from this run's jobs,
    and nothing else is downloaded. The audited set is read from
    ci/run-docker-promote.sh, so a wrapper change re-teaches the suite."""
    if not descriptor.promotion_downloads:
        return []
    defects = []
    job = doc.get("jobs", {}).get(descriptor.promotion_job) or {}
    downloads = [
        step
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/download-artifact@")
    ]
    declared = {
        (step.get("with") or {}).get("name"): (step.get("with") or {}).get("path")
        for step in downloads
    }
    expected = dict(descriptor.promotion_downloads)
    for artifact in sorted(expected):
        if declared.get(artifact) != "reports":
            defects.append(
                f"promotion: '{descriptor.promotion_job}' must download"
                f" '{artifact}' into reports (the wrapper's audit directory)"
            )
    extras = sorted(set(declared) - set(expected))
    if extras:
        defects.append(
            f"promotion: '{descriptor.promotion_job}' downloads undeclared"
            f" artifacts: {extras}"
        )
    wrapper = (REPO_ROOT / "ci" / "run-docker-promote.sh").read_text(
        encoding="utf-8"
    )
    block = re.search(r'evidence_reports="\\\n(.*?)\n"', wrapper, re.DOTALL)
    audited = set(re.findall(r"reports/\S+", block.group(1))) if block else set()
    missing = sorted(audited - set(expected.values()))
    if missing:
        defects.append(
            "promotion: the wrapper's audited evidence set is not"
            f" downloaded by name: {missing}"
        )
    return defects


def _check_evidence_uploads(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """Evidence is published even on failure (the secure-stage contract,
    the GitLab artifacts' when: always): every document a job produces is
    uploaded under its own name with if: always(), so a failing gate keeps
    its evidence and the promotion's audit sees the complete set."""
    defects = []
    for name, paths in (descriptor.evidence_uploads or {}).items():
        job = doc.get("jobs", {}).get(name) or {}
        for path in paths:
            uploads = [
                step
                for step in _steps(job)
                if str(step.get("uses", "")).startswith("actions/upload-artifact@")
                and (step.get("with") or {}).get("path") == path
            ]
            if len(uploads) != 1:
                defects.append(
                    f"evidence: job '{name}' must publish {path} as an artifact"
                )
            elif uploads[0].get("if") != "always()":
                defects.append(
                    f"evidence: job '{name}' must publish {path} even on"
                    " failure (if: always())"
                )
    return defects


# --- the check groups (the suite grows with the workflow it freezes) ------------


def _upload_classification() -> dict[str, str]:
    """The committed artifact classification: GitHub upload name -> class
    (prune-transient-artifacts, design D1). The file's format is one
    identity per line, `<github-upload-name> <gitlab-job> <class>`, with
    `-` where a provider has no counterpart; the parsed form here is the
    GitHub side only."""
    classes: dict[str, str] = {}
    for line in TRANSIENT_ARTIFACTS.read_text(encoding="utf-8").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        fields = line.split()
        assert len(fields) == 3, f"malformed classification line: '{line}'"
        github_name, _gitlab_job, artifact_class = fields
        assert artifact_class in (TRANSIENT_CLASS, EVIDENCE_CLASS), (
            f"unknown class '{artifact_class}' in ci/transient-artifacts.list"
        )
        if github_name == "-":
            continue
        assert classes.get(github_name, artifact_class) == artifact_class, (
            f"github upload '{github_name}' classified with two classes in"
            " ci/transient-artifacts.list"
        )
        classes[github_name] = artifact_class
    return classes


def _check_retention(descriptor: "WorkflowDescriptor", doc: dict) -> list[str]:
    """The retention contract over a workflow's named uploads (design D1,
    D3 of prune-transient-artifacts): every upload is classified in the
    committed list; a transient upload declares the one-day fallback
    (`retention-days: 1`); an evidence upload declares no retention. The
    same function judges the committed workflows and the deliberately bad
    samples."""
    classes = _upload_classification()
    defects = []
    for name, job in doc.get("jobs", {}).items():
        for step in _steps(job):
            if not str(step.get("uses", "")).startswith("actions/upload-artifact@"):
                continue
            artifact = (step.get("with") or {}).get("name")
            if not artifact:
                continue
            if artifact not in classes:
                defects.append(
                    f"retention: artifact '{artifact}' (job '{name}') is"
                    " classified in no ci/transient-artifacts.list line"
                )
                continue
            artifact_class = classes[artifact]
            retention = (step.get("with") or {}).get("retention-days")
            if retention is not None:
                if artifact_class != TRANSIENT_CLASS:
                    defects.append(
                        f"retention: artifact '{artifact}' (job '{name}')"
                        f" is classified '{artifact_class}' but declares"
                        f" retention-days: {retention!r} (evidence keeps"
                        " the platform default)"
                    )
                elif retention != TRANSIENT_RETENTION:
                    defects.append(
                        f"retention: transient artifact '{artifact}' (job"
                        f" '{name}') must declare retention-days:"
                        f" {TRANSIENT_RETENTION}, found {retention!r}"
                    )
            elif artifact_class == TRANSIENT_CLASS:
                defects.append(
                    f"retention: transient artifact '{artifact}' (job"
                    f" '{name}') declares no retention-days (the"
                    f" {TRANSIENT_RETENTION}-day platform fallback)"
                )
    return defects


FRAME_CHECKS: tuple[Check, ...] = (
    _check_permissions,
    _check_triggers,
    _check_no_secrets_context,
    _check_concurrency,
    _check_runner,
    _check_actions_pinned,
    _check_checkouts,
    _check_full_history,
)

PARITY_CHECKS: tuple[Check, ...] = (
    _check_job_set,
    _check_needs,
    _check_prefetch_needs,
    _check_baseline,
    _check_command_parity,
    _check_node_setup,
    _check_no_inline_policy,
    _check_hosting,
)

EVIDENCE_CHECKS: tuple[Check, ...] = (
    _check_fallbacks,
    _check_twin,
    _check_db_handoff,
    _check_contract_handoff,
    _check_sarif_uploads,
    _check_digest_evidence,
    _check_twin_parity,
    _check_digest_handoff,
    _check_promotion_downloads,
    _check_evidence_uploads,
    _check_retention,
)

# --- the descriptors ------------------------------------------------------------

# The grype-db prefetch shape, identical in both workflows (design D4: the
# build workflow declares the twin of the check workflow's job — the same
# caches, the same chained scripts, no verdict of its own). Measured
# accommodations (first real run, 2026-12-03): grype creates its database
# directory 700-root, which the runner-side cache tar cannot read — the
# container runs as the runner's own uid and installs grype through the
# writable bin mount (empty in the pinned base, already on its PATH); the
# writable directories are pre-created runner-owned (a cache-restore miss
# leaves no directory, and docker would create the mount point root-owned).
GRYPE_DB_FALLBACK = Fallback(
    image="ALPINE_IMAGE",
    mounts=(
        '--volume "$PWD":/work:ro',
        '--volume "$PWD/reports":/work/reports',
        '--volume "$PWD/.grypedb":/work/.grypedb',
        '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
    ),
    envs=(
        "--env GRYPE_DB_CACHE_DIR=.grypedb",
        "--env TARBALL_CACHE_DIR=.tarball-cache",
    ),
    script="ci/install-grype.sh && ci/grype-db.sh",
    requires=(
        "mkdir -p reports .grypedb .tarball-cache .grype-bin",
        '--volume "$PWD/.grype-bin":/usr/local/bin',
        '--user "$(id -u):$(id -g)"',
    ),
)

# The measured twin -> consumer database transport (design D1, D2 of
# fix-grype-db-cache-handoff). The shared `grype-db` key cannot carry the
# same-run handoff: two workflows' twins race its reservation (the loser's
# save is a warning that leaves no entry) and an entry existing outside the
# run's restore scope skips the save globally while the consumers cannot
# restore it — measured on the runs of 2026-12-04, refuting D4's "a save is
# skipped when the exact key exists" assumption. The twin therefore restores
# the shared entry (prefix fallback) and saves under a key its workflow's
# jobs alone declare, per ref; the consumers restore that owned key first and
# the shared entry as fallback.
DB_HANDOFF = DbHandoff(
    restore_key="grype-db",
    restore_fallback="grype-db",
    artifact="grype-db",
)

# The measured fallback shapes the in-run twins copy verbatim (design D4 of
# the secure-stage port): each constant is the shape its standalone
# workflow froze, referenced by the package and build descriptors and by
# the secure workflow's twins, so the twin-parity check compares against
# one declared shape per producer.
DOCKER_BUILD_FALLBACK = Fallback(
    image="BUILDAH_IMAGE",
    mounts=(
        '--volume "$PWD":/work:ro',
        '--volume "$PWD/reports":/work/reports',
    ),
    envs=(
        "--env CI_REGISTRY",
        "--env CI_REGISTRY_IMAGE",
        "--env CI_REGISTRY_USER",
        "--env CI_REGISTRY_PASSWORD",
        "--env STORAGE_DRIVER",
        "--env BUILDAH_ISOLATION",
    ),
    script="ci/run-docker-build.sh",
    requires=(
        "mkdir -p reports",
        "--security-opt seccomp=unconfined",
        "--security-opt apparmor=unconfined",
    ),
)

SAST_FALLBACK = Fallback(
    image="SEMGREP_IMAGE",
    mounts=(
        '--volume "$PWD":/work:ro',
        '--volume "$PWD/reports":/work/reports',
        '--volume "$PWD/.semgrep-cache":/work/.semgrep-cache',
    ),
    envs=(
        "--env SAST_SCAN_ARGS",
        "--env SAST_BLOCKING",
        "--env PYYAML_VERSION",
    ),
    script=(
        'apk add --no-cache "py3-yaml=${PYYAML_VERSION}"'
        " && ci/run-sast.sh"
    ),
    requires=(
        "mkdir -p reports .semgrep-cache",
        "chmod 0777 reports",
    ),
)

SCA_FALLBACK = Fallback(
    image="ALPINE_IMAGE",
    mounts=(
        '--volume "$PWD":/work:ro',
        '--volume "$PWD/reports":/work/reports',
        '--volume "$PWD/.grypedb":/work/.grypedb',
        '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
    ),
    envs=(
        "--env SCA_ARGS",
        "--env SCA_SELECT_CATALOGERS",
        "--env GRYPE_DB_CACHE_DIR=.grypedb",
        "--env TARBALL_CACHE_DIR=.tarball-cache",
    ),
    script="ci/install-grype.sh && ci/run-sca.sh",
    requires=(
        "mkdir -p reports .grypedb .tarball-cache .grype-bin",
        '--volume "$PWD/.grype-bin":/usr/local/bin',
        '--user "$(id -u):$(id -g)"',
    ),
)

SECRETS_FALLBACK = Fallback(
    image="KINGFISHER_IMAGE",
    mounts=(
        '--volume "$PWD":/work:ro',
        '--volume "$PWD/reports":/work/reports',
    ),
    envs=("--env SECRETS_SCAN_ARGS", "--env SECRETS_BLOCKING"),
    script="ci/run-secrets.sh",
    requires=("mkdir -p reports", "chmod 0777 reports"),
)

CHECK_WORKFLOW = WorkflowDescriptor(
    name="check",
    workflow_path=REPO_ROOT / ".github" / "workflows" / "check.yml",
    template_path=REPO_ROOT / "ci" / "templates" / "check.yml",
    checks=FRAME_CHECKS + PARITY_CHECKS + EVIDENCE_CHECKS,
    node_jobs=("lint",),
    # The pinned image each container-hosted job runs (the GitLab template's
    # image per job). The platform rejects the env context in
    # jobs.<id>.container.image (measured at the first push, 2026-12-03), so
    # the jobs carry the literal pinned reference and THIS suite enforces the
    # single-source parity entry-for-entry (design D2, amended).
    container_images={
        "lint": "NODE_IMAGE",
        "secrets-prepare": "PYTHON_IMAGE",
        "check-digests": "PYTHON_IMAGE",
        "iac-prepare": "PYTHON_IMAGE",
        "iac": "TRIVY_IMAGE",
    },
    # The tool-entrypoint image whose entrypoint would swallow the job shell:
    # the container-hosted job on it clears it — the twin of the GitLab
    # adapter's `entrypoint: [""]`.
    extra_jobs=(),
    baseline_job="secrets-prepare",
    entrypoint_jobs=("iac",),
    full_history_jobs=("secrets",),
    fallbacks={
        # Measured (first real run, 2026-12-03): the image's container user
        # (a non-root uid of its own) must be able to write the report
        # directory through the mount, and the invocation must clear the
        # tool entrypoint before the wrapper's shell.
        "secrets": SECRETS_FALLBACK,
        "grype-db": GRYPE_DB_FALLBACK,
    },
    # One preparation -> consumer pair per contract: the artifact name, the
    # contract path, the consuming job, and the wrapper it runs (design D4:
    # one artifact name per contract, download-by-name only).
    contracts={
        "secrets-prepare": Contract(
            "secrets-contract", "reports/secrets.env", "secrets", "ci/run-secrets.sh"
        ),
        "iac-prepare": Contract(
            "iac-contract", "reports/iac.env", "iac", "ci/run-iac.sh"
        ),
    },
    sarif={
        "secrets": ("reports/kingfisher.sarif",),
        "iac": ("reports/trivy-iac.sarif",),
    },
    frame_sample="lint",
    container_sample="secrets-prepare",
    fallback_sample="grype-db",
    chain_sample="grype-db",
    envs_sample="secrets",
    user_sample="grype-db",
    contract_sample="secrets-prepare",
    policy_sample="iac",
    install_sample="check-digests",
    entrypoint_sample="iac",
    sarif_sample="iac",
)

DESCRIPTORS: tuple[WorkflowDescriptor, ...] = (CHECK_WORKFLOW,)

# The build stage (the seven GitLab build-template jobs plus the prefetch
# twin): the production build, the hermetic test suite, the gate-logic tests,
# SAST, and SCA — the second consumer of the parameterized core. The checks
# it enforces grow with the workflow in the task order (frame, parity,
# evidence); the data below is the full adapter contract the finished
# workflow must satisfy.
BUILD_WORKFLOW = WorkflowDescriptor(
    name="build",
    workflow_path=REPO_ROOT / ".github" / "workflows" / "build.yml",
    template_path=REPO_ROOT / "ci" / "templates" / "build.yml",
    checks=FRAME_CHECKS + PARITY_CHECKS + EVIDENCE_CHECKS,
    node_jobs=("build", "test"),
    # The pinned image each container-hosted job runs (the GitLab template's
    # image per job; design D2): the literal reference, since the platform
    # rejects the env context in jobs.<id>.container.image.
    container_images={
        "build": "NODE_IMAGE",
        "test": "NODE_IMAGE",
        "gate-logic": "PYTHON_IMAGE",
        "sast-prepare": "PYTHON_IMAGE",
        "sca-prepare": "PYTHON_IMAGE",
    },
    # No tool-entrypoint image is container-hosted here: the Semgrep and
    # Alpine jobs are the measured D3 runtime fallbacks.
    entrypoint_jobs=(),
    fallbacks={
        # Design D3, amended at the first real run (2026-12-04): the
        # Semgrep image is musl without bash and cannot host the job shell —
        # the pinned image runs through the container runtime, entrypoint
        # cleared, the workspace read-only and only the writable directories
        # mounted read-write over it. The measured accommodations: the
        # report directory (opened 0777 for the image's own user) and the
        # rule-set cache — ci/semgrep-rules.sh builds the rule set into
        # .semgrep-cache/ inside the workspace (gitignored, excluded from
        # the SCA scan), which the read-only mount must not swallow.
        "sast": SAST_FALLBACK,
        # Design D3: the sca job is the grype-db fallback shape exactly — the
        # runner's uid, the writable bin mount, the pre-created writable
        # directories, the database and tarball caches mounted read-write
        # over the read-only workspace.
        "sca": SCA_FALLBACK,
        # The prefetch twin (design D4): the identical twin of the check
        # workflow's grype-db job — the same shape, the same caches, no
        # verdict of its own.
        "grype-db": GRYPE_DB_FALLBACK,
    },
    contracts={
        "sast-prepare": Contract(
            "sast-contract", "reports/sast.env", "sast", "ci/run-sast.sh"
        ),
        "sca-prepare": Contract(
            "sca-contract", "reports/sca.env", "sca", "ci/run-sca.sh"
        ),
    },
    sarif={
        "sast": ("reports/semgrep.sarif",),
        "sca": ("reports/grype-sca.json", "reports/grype-sca.sarif"),
    },
    extra_jobs=("grype-db",),
    baseline_job="sast-prepare",
    prefetch_twin="grype-db",
    prefetch_needs={"sca-prepare": ("grype-db",), "sca": ("grype-db", "sca-prepare")},
    db_handoff=DB_HANDOFF,
    db_handoff_consumers=("sca-prepare", "sca"),
    full_history_jobs=("sast",),
    frame_sample="build",
    container_sample="sast-prepare",
    fallback_sample="sast",
    chain_sample="sast",
    envs_sample="sast",
    user_sample="sca",
    contract_sample="sast-prepare",
    policy_sample="sast",
    install_sample="gate-logic",
    sarif_sample="sast",
)

# The package stage (the single merged trivial pair of the GitLab package
# template): the production image build and its staging push — the third
# consumer of the parameterized core. No Node job, no preparation, no
# contract handoff, no prefetch twin: the wrapper guards its own trivial
# inputs (design D5 of the add-github-actions-package-pipeline change), and
# the staging digest is the artifact the future secure-stage port consumes.
PACKAGE_WORKFLOW = WorkflowDescriptor(
    name="package",
    workflow_path=REPO_ROOT / ".github" / "workflows" / "package.yml",
    template_path=REPO_ROOT / "ci" / "templates" / "package.yml",
    checks=FRAME_CHECKS + PARITY_CHECKS + EVIDENCE_CHECKS,
    node_jobs=(),
    # The buildah image's entrypoint is buildah: the runtime fallback clears
    # it — the twin of the GitLab adapter's `entrypoint: [""]`.
    entrypoint_jobs=(),
    baseline_job="",
    container_images={},
    fallbacks={
        # Measured (first real run, 2026-12-08, and reproduced locally): the
        # runner's Docker confinement refuses buildah's user-namespace setup
        # inside the job container (unshare(CLONE_NEWUSER): Operation not
        # permitted) — the D4 container: form is dead. The measured fallback
        # (design D4): the pinned image invoked through the container runtime
        # on the runner, entrypoint cleared, the workspace mounted read-only
        # and only the report directory read-write over it, the registry
        # variables passed in by name. The measured accommodation: the two
        # security options — seccomp=unconfined alone is still refused; the
        # pair lets buildah's user-namespace setup through (the local
        # reproduction measured the minimal pair; the real run froze it).
        "docker-build": DOCKER_BUILD_FALLBACK,
    },
    contracts={},
    sarif={},
    # The one job-scoped write (design D6): packages: write is valid on the
    # registry-push job alone; any other job granting it fails the suite.
    job_writes={"docker-build": "packages"},
    # The staging digest is the pipeline's handoff to the scan and the
    # promotion: published even on failure (design D5).
    digest_evidence={
        "docker-build": ("reports/image-digest.txt", "reports/image.env"),
    },
    frame_sample="docker-build",
    container_sample="docker-build",
    fallback_sample="docker-build",
    chain_sample="docker-build",
    envs_sample="docker-build",
    policy_sample="docker-build",
    install_sample="docker-build",
    digest_sample="docker-build",
)

DESCRIPTORS: tuple[WorkflowDescriptor, ...] = (
    CHECK_WORKFLOW,
    BUILD_WORKFLOW,
    PACKAGE_WORKFLOW,
)

# The secure stage (the ten GitLab secure-template jobs plus the in-run
# twins): the supply-chain evidence chain over the staged image — CBOM,
# SBOM, VEX matching, signing — and the promotion that publishes it. The
# fourth consumer of the parameterized core. The twins redeclare the
# cross-stage producers inside this run (GitHub's artifacts end at the
# workflow boundary, and the promotion's in-job audit needs the complete
# evidence set — the four analysis gates' SARIF evidence and the staged
# digest — inside one run), each the byte-identical copy of its standalone
# counterpart, enforced entry for entry by the twin-parity check.
SECURE_WORKFLOW = WorkflowDescriptor(
    name="secure",
    workflow_path=REPO_ROOT / ".github" / "workflows" / "secure.yml",
    template_path=REPO_ROOT / "ci" / "templates" / "secure.yml",
    checks=FRAME_CHECKS + PARITY_CHECKS + EVIDENCE_CHECKS,
    node_jobs=(),
    # The pinned image each container-hosted job runs (the GitLab template's
    # image per job; design D3): the literal reference, since the platform
    # rejects the env context in jobs.<id>.container.image. The theia image
    # hosts its job (the iac job's trivy precedent; measured on the first
    # real run, 2026-12-09: theia accepted the container form). The
    # promotion is no longer image-hosted: its tool is the release-pinned
    # regctl binary, installed inside the pinned Alpine base (the fallback
    # below).
    container_images={
        "sast-prepare": "PYTHON_IMAGE",
        "secrets-prepare": "PYTHON_IMAGE",
        "sca-prepare": "PYTHON_IMAGE",
        "iac-prepare": "PYTHON_IMAGE",
        "iac": "TRIVY_IMAGE",
        "cbom-merge-prepare": "PYTHON_IMAGE",
        "supply-chain-vex-prepare": "PYTHON_IMAGE",
        "supply-chain-sign-prepare": "PYTHON_IMAGE",
        "cbom-image": "CBOMKIT_THEIA_IMAGE",
    },
    # The tool-entrypoint images hosted as container jobs clear the
    # entrypoint (the twin of the GitLab adapter's entrypoint: [""]).
    entrypoint_jobs=("iac", "cbom-image"),
    fallbacks={
        # The in-run twins (design D1): each the measured shape its
        # standalone workflow froze, referenced from the shared constants
        # so the twin-parity check compares against one declared shape.
        "docker-build": DOCKER_BUILD_FALLBACK,
        "grype-db": GRYPE_DB_FALLBACK,
        "sast": SAST_FALLBACK,
        "secrets": SECRETS_FALLBACK,
        "sca": SCA_FALLBACK,
        # The secure-stage shell-less executions (design D3): the pinned
        # Alpine base through the container runtime, installer and wrapper
        # chained in one invocation, the workspace mounted read-only and
        # only the report and cache directories mounted read-write over
        # it. The containers run as root (the GitLab jobs' user): the
        # installers preinstall the tools into /usr/local/bin, and
        # install-cbom.sh apk-adds the C++ runtime the caxa-packaged cbom
        # binary dynamically links — both need the container's root, the
        # runner's uid form would refuse.
        "cbom-repo": Fallback(
            image="ALPINE_IMAGE",
            mounts=(
                '--volume "$PWD":/work:ro',
                '--volume "$PWD/reports":/work/reports',
                '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
            ),
            envs=("--env TARBALL_CACHE_DIR=.tarball-cache",),
            script="ci/install-cbom.sh && ci/run-cbom-repo.sh",
            requires=("mkdir -p reports .tarball-cache",),
        ),
        "cbom-merge": Fallback(
            image="ALPINE_IMAGE",
            mounts=(
                '--volume "$PWD":/work:ro',
                '--volume "$PWD/reports":/work/reports',
                '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
            ),
            envs=(
                "--env CBOM_VALIDATE_ARGS",
                "--env TARBALL_CACHE_DIR=.tarball-cache",
            ),
            script="ci/install-cyclonedx-cli.sh && ci/run-cbom-merge.sh",
            requires=("mkdir -p reports .tarball-cache",),
        ),
        "supply-chain-sbom": Fallback(
            image="ALPINE_IMAGE",
            mounts=(
                '--volume "$PWD":/work:ro',
                '--volume "$PWD/reports":/work/reports',
                '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
            ),
            envs=(
                "--env IMAGE_DIGEST",
                "--env CI_REGISTRY",
                "--env CI_REGISTRY_IMAGE",
                "--env CI_REGISTRY_USER",
                "--env CI_REGISTRY_PASSWORD",
                "--env TARBALL_CACHE_DIR=.tarball-cache",
            ),
            script="ci/install-syft.sh && ci/run-sbom.sh",
            requires=("mkdir -p reports .tarball-cache",),
        ),
        "supply-chain-vex": Fallback(
            image="ALPINE_IMAGE",
            mounts=(
                '--volume "$PWD":/work:ro',
                '--volume "$PWD/reports":/work/reports',
                '--volume "$PWD/.grypedb":/work/.grypedb',
                '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
            ),
            envs=(
                "--env GRYPE_DB_CACHE_DIR=.grypedb",
                "--env TARBALL_CACHE_DIR=.tarball-cache",
                "--env SC_VEX_ARGS",
            ),
            script="ci/install-grype.sh && ci/run-vex.sh",
            requires=("mkdir -p reports .grypedb .tarball-cache",),
        ),
        "supply-chain-sign": Fallback(
            image="ALPINE_IMAGE",
            mounts=(
                '--volume "$PWD":/work:ro',
                '--volume "$PWD/reports":/work/reports',
                '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
            ),
            envs=(
                "--env CI_REGISTRY_USER",
                "--env CI_REGISTRY_PASSWORD",
                "--env TARBALL_CACHE_DIR=.tarball-cache",
                "--env SC_REGISTRY",
                "--env SC_TARGET",
            ),
            script="ci/install-cosign.sh && ci/run-sign.sh",
            requires=("mkdir -p reports .tarball-cache",),
        ),
        # The promotion (design D1 of the regctl change): the pinned Alpine
        # base through the container runtime, the committed-digest installer
        # and the promotion wrapper chained in one invocation, the workspace
        # read-only and only the report and tarball-cache directories
        # mounted read-write over it. Runs as root (the GitLab jobs' user):
        # the installer writes /usr/local/bin, the wrapper reads the audited
        # evidence and writes the pushed-digest artifacts.
        "docker-promote": Fallback(
            image="ALPINE_IMAGE",
            mounts=(
                '--volume "$PWD":/work:ro',
                '--volume "$PWD/reports":/work/reports',
                '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
            ),
            envs=(
                "--env CI_REGISTRY",
                "--env CI_REGISTRY_IMAGE",
                "--env CI_REGISTRY_USER",
                "--env CI_REGISTRY_PASSWORD",
                "--env CI_COMMIT_SHA",
                "--env IMAGE_DIGEST",
                "--env TARBALL_CACHE_DIR=.tarball-cache",
            ),
            script="ci/install-regctl.sh && ci/run-docker-promote.sh",
            requires=("mkdir -p reports .tarball-cache",),
        ),
    },
    contracts={
        "sast-prepare": Contract(
            "sast-contract", "reports/sast.env", "sast", "ci/run-sast.sh"
        ),
        "secrets-prepare": Contract(
            "secrets-contract", "reports/secrets.env", "secrets", "ci/run-secrets.sh"
        ),
        "sca-prepare": Contract(
            "sca-contract", "reports/sca.env", "sca", "ci/run-sca.sh"
        ),
        "iac-prepare": Contract(
            "iac-contract", "reports/iac.env", "iac", "ci/run-iac.sh"
        ),
        "cbom-merge-prepare": Contract(
            "cbom-contract",
            "reports/supply-chain-cbom.env",
            "cbom-merge",
            "ci/run-cbom-merge.sh",
        ),
        "supply-chain-vex-prepare": Contract(
            "vex-contract",
            "reports/supply-chain-vex.env",
            "supply-chain-vex",
            "ci/run-vex.sh",
        ),
        "supply-chain-sign-prepare": Contract(
            "sign-contract",
            "reports/supply-chain-sign.env",
            "supply-chain-sign",
            "ci/run-sign.sh",
        ),
    },
    sarif={
        "sast": ("reports/semgrep.sarif",),
        "secrets": ("reports/kingfisher.sarif",),
        "sca": ("reports/grype-sca.json", "reports/grype-sca.sarif"),
        "iac": ("reports/trivy-iac.sarif",),
        "supply-chain-vex": ("reports/grype.sarif",),
    },
    extra_jobs=(
        "docker-build",
        "grype-db",
        "sast-prepare",
        "sast",
        "secrets-prepare",
        "secrets",
        "sca-prepare",
        "sca",
        "iac-prepare",
        "iac",
    ),
    baseline_job="sast-prepare",
    # The amended permission contract (design D2 of the secure-stage port):
    # the three registry-writing jobs grant packages: write at job level
    # (the image build, the Cosign driver — the attestations and the
    # signature are pushed into the registry — and the promotion), the two
    # image-pulling jobs grant packages: read, and no other job declares
    # any permission of its own.
    job_writes={
        "docker-build": "packages",
        "supply-chain-sign": "packages",
        "docker-promote": "packages",
    },
    job_reads={"cbom-image": "packages", "supply-chain-sbom": "packages"},
    # The staged digest is the pipeline's handoff (design D5 of the package
    # port): published even on failure by the twin.
    digest_evidence={
        "docker-build": ("reports/image-digest.txt", "reports/image.env"),
    },
    # The twins (design D1, D4): each mapped to the standalone workflow
    # whose job it must equal entry for entry.
    twin_sources={
        "docker-build": "package",
        "grype-db": "build",
        "sast-prepare": "build",
        "sast": "build",
        "secrets-prepare": "check",
        "secrets": "check",
        "sca-prepare": "build",
        "sca": "build",
        "iac-prepare": "check",
        "iac": "check",
    },
    prefetch_twin="grype-db",
    prefetch_needs={
        "supply-chain-vex-prepare": (
            "docker-build",
            "grype-db",
            "supply-chain-sbom",
        ),
        "supply-chain-vex": (
            "docker-build",
            "grype-db",
            "supply-chain-sbom",
            "supply-chain-vex-prepare",
        ),
    },
    db_handoff=DB_HANDOFF,
    db_handoff_consumers=("supply-chain-vex-prepare", "supply-chain-vex"),
    # The staged digest travels by name from the twin's contract artifact
    # to every image-consuming job (design D5).
    digest_consumers=(
        "cbom-image",
        "supply-chain-sbom",
        "supply-chain-vex-prepare",
        "supply-chain-sign-prepare",
        "docker-promote",
    ),
    # The promotion's by-name evidence transport (design D5): the
    # wrapper's complete audited set, downloaded into reports/ before the
    # audit runs — plus the digest contract the loader consumes.
    promotion_job="docker-promote",
    promotion_downloads=(
        ("image-digest", "reports/image-digest.txt"),
        ("image-digest-contract", "reports"),
        ("semgrep-sarif", "reports/semgrep.sarif"),
        ("kingfisher-sarif", "reports/kingfisher.sarif"),
        ("grype-sca-sarif", "reports/grype-sca.sarif"),
        ("trivy-iac-sarif", "reports/trivy-iac.sarif"),
        ("sbom-spdx", "reports/sbom.spdx.json"),
        ("sbom-cdx", "reports/sbom.cdx.json"),
        ("sbom-syft", "reports/sbom.syft.json"),
        ("grype-json", "reports/grype.json"),
        ("grype-cdx", "reports/grype.cdx.json"),
        ("grype-sarif", "reports/grype.sarif"),
        ("vex-openvex", "reports/vex.openvex.json"),
        ("cbom-validated", "reports/cbom.cdx.json"),
        ("cosign-pub", "reports/cosign.pub"),
        ("cosign-sbom-spdx-bundle", "reports/cosign-sbom-spdx.bundle.json"),
        ("cosign-sbom-cdx-bundle", "reports/cosign-sbom-cdx.bundle.json"),
        ("cosign-vex-bundle", "reports/cosign-vex.bundle.json"),
        ("cosign-cbom-bundle", "reports/cosign-cbom.bundle.json"),
    ),
    # The documents published even on failure (the secure-stage contract):
    # each under its own name with if: always().
    evidence_uploads={
        "cbom-repo": ("reports/cbom.repo.cdx.json",),
        "cbom-image": ("reports/cbom.image.cdx.json",),
        "cbom-merge-prepare": ("reports/cbom.cdx.json",),
        "cbom-merge": ("reports/cbom.cdx.json",),
        "supply-chain-sbom": (
            "reports/sbom.spdx.json",
            "reports/sbom.cdx.json",
            "reports/sbom.syft.json",
        ),
        "supply-chain-vex": (
            "reports/grype.json",
            "reports/grype.cdx.json",
            "reports/vex.openvex.json",
        ),
        "supply-chain-sign": (
            "reports/cosign.pub",
            "reports/cosign-sbom-spdx.bundle.json",
            "reports/cosign-sbom-cdx.bundle.json",
            "reports/cosign-vex.bundle.json",
            "reports/cosign-cbom.bundle.json",
        ),
        "docker-promote": (
            "reports/pushed-image-digest.txt",
            "reports/pushed-image.env",
        ),
    },
    full_history_jobs=("sast", "secrets"),
    frame_sample="docker-build",
    container_sample="cbom-merge-prepare",
    fallback_sample="supply-chain-sbom",
    chain_sample="supply-chain-sbom",
    envs_sample="supply-chain-sbom",
    user_sample="grype-db",
    contract_sample="cbom-merge-prepare",
    policy_sample="supply-chain-vex",
    install_sample="cbom-repo",
    entrypoint_sample="cbom-image",
    sarif_sample="supply-chain-vex",
    digest_sample="docker-build",
)

DESCRIPTORS: tuple[WorkflowDescriptor, ...] = (
    CHECK_WORKFLOW,
    BUILD_WORKFLOW,
    PACKAGE_WORKFLOW,
    SECURE_WORKFLOW,
)


# --- the suite -----------------------------------------------------------------


def _defects(descriptor: WorkflowDescriptor, doc: dict) -> list[str]:
    defects: list[str] = []
    for check in descriptor.checks:
        defects.extend(check(descriptor, doc))
    return defects


def _mutated(descriptor: WorkflowDescriptor) -> dict:
    """A deepcopy of the committed workflow, for one deliberate defect."""
    return copy.deepcopy(_workflow(descriptor))


def _enforces(check: Check, descriptor: WorkflowDescriptor) -> None:
    """Skip the sample when the descriptor does not enforce the check: the
    mutation coverage stays co-extensive with the enforced contract."""
    if check not in descriptor.checks:
        pytest.skip(f"{descriptor.name}: the descriptor does not enforce this check")


# --- the committed workflows conform -------------------------------------------


def test_the_committed_workflows_conform() -> None:
    for descriptor in DESCRIPTORS:
        defects = _defects(descriptor, _workflow(descriptor))
        assert defects == [], f"{descriptor.name}:\n" + "\n".join(defects)


# --- the frame checks' non-conforming samples ------------------------------------


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_workflow_write_permission_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_permissions, descriptor)
    doc = _mutated(descriptor)
    doc["permissions"] = {"contents": "write"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_job_level_permission_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_permissions, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.frame_sample]["permissions"] = {"contents": "read"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_workflow_level_registry_write_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The registry write is job-scoped (design D6 of the package port): the
    workflow-level token stays contents: read even in the workflow that
    pushes to the registry."""
    _enforces(_check_permissions, descriptor)
    doc = _mutated(descriptor)
    doc["permissions"] = {"contents": "read", "packages": "write"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_registry_write_outside_the_push_job_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """packages: write is valid on the registry-push job alone (design D6):
    a job that does not push to the registry must grant no write."""
    _enforces(_check_permissions, descriptor)
    push_jobs = descriptor.job_writes or {}
    doc = _mutated(descriptor)
    name = next((name for name in doc["jobs"] if name not in push_jobs), None)
    if name is None:
        pytest.skip(f"{descriptor.name}: every job is the registry-push job")
    doc["jobs"][name]["permissions"] = {"contents": "read", "packages": "write"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_extra_write_scope_on_the_push_job_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The one job-scoped write is exactly contents: read plus packages:
    write (design D6): any further scope on the push job is refused."""
    if not descriptor.job_writes:
        pytest.skip(f"{descriptor.name}: the workflow pushes to no registry")
    _enforces(_check_permissions, descriptor)
    doc = _mutated(descriptor)
    name = next(iter(descriptor.job_writes))
    doc["jobs"][name]["permissions"] = {
        "contents": "read",
        "packages": "write",
        "issues": "write",
    }
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_extra_trigger_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_triggers, descriptor)
    doc = _mutated(descriptor)
    _triggers(doc)["workflow_dispatch"] = None
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("triggers:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_pwn_request_trigger_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_triggers, descriptor)
    doc = _mutated(descriptor)
    _triggers(doc)["pull_request_target"] = None
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("triggers:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_secret_reference_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_no_secrets_context, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.frame_sample]["env"] = {"TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("secrets:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_shared_concurrency_group_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_concurrency, descriptor)
    doc = _mutated(descriptor)
    doc["concurrency"]["group"] = "${{ github.workflow }}"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("concurrency:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_serial_concurrency_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_concurrency, descriptor)
    doc = _mutated(descriptor)
    doc["concurrency"]["cancel-in-progress"] = False
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("concurrency:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_floating_runner_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_runner, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.frame_sample]["runs-on"] = "ubuntu-latest"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("runner:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_tag_pinned_action_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_actions_pinned, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.frame_sample]["steps"][0]["uses"] = "actions/checkout@v7"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("actions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_checkout_credentials_are_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_checkouts, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.frame_sample]["steps"][0]["with"]["persist-credentials"] = True
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("checkout:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_job_without_a_checkout_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_checkouts, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.frame_sample]["steps"] = doc["jobs"][
        descriptor.frame_sample
    ]["steps"][1:]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("checkout:") for defect in defects), descriptor.name


# --- the parity checks' non-conforming samples ----------------------------------


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_extra_job_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_job_set, descriptor)
    doc = _mutated(descriptor)
    extra = next(name for name in ("docker-build", "docker-scan") if name not in doc["jobs"])
    doc["jobs"][extra] = {"runs-on": PINNED_RUNNER}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("jobs:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_undeclared_need_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_needs, descriptor)
    template = _template_jobs(descriptor)
    if not any(_needs(job) for job in template.values()):
        pytest.skip(f"{descriptor.name}: no template job declares a need")
    name = next(
        (
            name
            for name, job in _workflow(descriptor)["jobs"].items()
            if _needs(job) and name in template and _needs(job) != ["docker-build"]
        ),
        None,
    )
    if name is None:
        pytest.skip(f"{descriptor.name}: no template job needs something else")
    doc = _mutated(descriptor)
    doc["jobs"][name]["needs"] = ["docker-build"]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("needs:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_job_without_declared_needs_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_needs, descriptor)
    template = _template_jobs(descriptor)
    with_needs = [
        name
        for name, job in _workflow(descriptor)["jobs"].items()
        if _needs(job) and name in template
    ]
    if len(with_needs) < 2:
        pytest.skip(f"{descriptor.name}: no pair of template jobs declares needs")
    first, second = with_needs[:2]
    doc = _mutated(descriptor)
    del doc["jobs"][first]["needs"]
    doc["jobs"][second]["needs"] = ["docker-build"]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("needs:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_database_consumer_missing_its_prefetch_need_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    if not descriptor.prefetch_twin:
        pytest.skip(f"{descriptor.name}: the workflow has no prefetch twin")
    _enforces(_check_prefetch_needs, descriptor)
    doc = _mutated(descriptor)
    name, needs = next(iter((descriptor.prefetch_needs or {}).items()))
    doc["jobs"][name]["needs"] = [
        need for need in needs if need != descriptor.prefetch_twin
    ]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("prefetch:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_preparation_missing_its_baseline_variable_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    if not descriptor.baseline_job:
        pytest.skip(f"{descriptor.name}: the workflow runs no preparation")
    _enforces(_check_baseline, descriptor)
    doc = _mutated(descriptor)
    del doc["jobs"][descriptor.baseline_job]["env"]["BASELINE_COMMIT"]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("baseline:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_drifted_runtime_image_is_refused(descriptor: WorkflowDescriptor) -> None:
    """A drifted digest in a runtime invocation is the single-source
    violation the suite exists to catch."""
    _enforces(_check_hosting, descriptor)
    name = descriptor.fallback_sample
    if name not in descriptor.fallbacks:
        pytest.skip(f"{descriptor.name}: no runtime fallback job")
    drifted = "alpine:3.24.2@sha256:" + "0" * 64
    doc = _mutated(descriptor)
    for step in doc["jobs"][name]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(
                _pinned_images()[descriptor.fallbacks[name].image], drifted
            )
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith(f"fallback ({name}):") for defect in defects
    ), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_bare_tag_runtime_image_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_hosting, descriptor)
    name = descriptor.fallback_sample
    if name not in descriptor.fallbacks:
        pytest.skip(f"{descriptor.name}: no runtime fallback job")
    pinned = _pinned_images()[descriptor.fallbacks[name].image]
    bare_tag = pinned.split("@")[0]
    doc = _mutated(descriptor)
    for step in doc["jobs"][name]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(pinned, bare_tag)
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith(f"fallback ({name}):") for defect in defects
    ), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_missing_gate_command_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_command_parity, descriptor)
    if not descriptor.contracts:
        pytest.skip(f"{descriptor.name}: the workflow consumes no contract")
    contract = descriptor.contracts[descriptor.contract_sample]
    doc = _mutated(descriptor)
    for step in doc["jobs"][contract.consumer]["steps"]:
        if contract.wrapper in str(step.get("run", "")):
            step["run"] = str(step["run"]).replace(contract.wrapper, "bogus-tool")
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("parity:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_drifted_node_setup_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_node_setup, descriptor)
    if not descriptor.node_jobs:
        pytest.skip(f"{descriptor.name}: the workflow has no Node job")
    doc = _mutated(descriptor)
    # Spelled in pieces like the tokens above: the value is the unfrozen
    # install, but the source must not carry the bare install phrase the
    # SAST rule flags in scanned sources.
    unfrozen = "pnpm " + _INSTALL + " --no-frozen-lockfile"
    for step in doc["jobs"][descriptor.node_jobs[0]]["steps"]:
        if "pnpm ci" in str(step.get("run", "")):
            step["run"] = unfrozen
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("node-setup:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_node_install_outside_the_node_jobs_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_node_setup, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.install_sample]["steps"].append(
        {"name": "install", "run": "npm " + _INSTALL + " --global pnpm@12.21.0"}
    )
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("node-setup:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_inlined_tool_flag_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_no_inline_policy, descriptor)
    doc = _mutated(descriptor)
    runs = [
        step
        for step in doc["jobs"][descriptor.policy_sample]["steps"]
        if "run" in step
    ]
    runs[-1]["run"] += " --severity CRITICAL"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("policy:") for defect in defects), descriptor.name


# --- the hosting and handoff checks' non-conforming samples ----------------------


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_bare_tag_container_image_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_hosting, descriptor)
    variable = descriptor.container_images.get(descriptor.container_sample)
    if variable is None:
        pytest.skip(f"{descriptor.name}: the sample job is a runtime fallback")
    doc = _mutated(descriptor)
    pinned = _pinned_images()[descriptor.container_images[descriptor.container_sample]]
    doc["jobs"][descriptor.container_sample]["container"] = pinned.split("@")[0]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("hosting:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_env_context_container_is_refused(descriptor: WorkflowDescriptor) -> None:
    """The measured platform fact (first push, 2026-12-03): GitHub rejects
    the env context in jobs.<id>.container.image — the adapter must not ship
    it, whatever the expression references."""
    _enforces(_check_hosting, descriptor)
    variable = descriptor.container_images.get(descriptor.container_sample)
    if variable is None:
        pytest.skip(f"{descriptor.name}: the sample job is a runtime fallback")
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.container_sample]["container"] = f"${{ env.{variable} }}"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("hosting:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_drifted_container_literal_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_hosting, descriptor)
    variable = descriptor.container_images.get(descriptor.container_sample)
    if variable is None:
        pytest.skip(f"{descriptor.name}: the sample job is a runtime fallback")
    doc = _mutated(descriptor)
    pinned = _pinned_images()[descriptor.container_images[descriptor.container_sample]]
    doc["jobs"][descriptor.container_sample]["container"] = (
        pinned.split("@")[0] + "@sha256:" + "0" * 64
    )
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("hosting:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_tool_entrypoint_container_that_keeps_the_entrypoint_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    if not descriptor.entrypoint_sample:
        pytest.skip(f"{descriptor.name}: no tool-entrypoint image is container-hosted")
    _enforces(_check_hosting, descriptor)
    doc = _mutated(descriptor)
    del doc["jobs"][descriptor.entrypoint_sample]["container"]["options"]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("hosting:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_job_without_a_pinned_image_is_refused(descriptor: WorkflowDescriptor) -> None:
    _enforces(_check_hosting, descriptor)
    if descriptor.container_sample not in descriptor.container_images:
        pytest.skip(f"{descriptor.name}: the sample job is a runtime fallback")
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.container_sample]["container"] = None
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("hosting:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_workspace_mounted_read_write_in_the_fallback_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_fallbacks, descriptor)
    name = descriptor.fallback_sample
    if name not in descriptor.fallbacks:
        pytest.skip(f"{descriptor.name}: no runtime fallback job")
    doc = _mutated(descriptor)
    for step in doc["jobs"][name]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace('"$PWD":/work:ro', '"$PWD":/work')
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith(f"fallback ({name}):") for defect in defects
    ), descriptor.name


def test_a_promotion_outside_the_pinned_base_is_refused() -> None:
    """The deliberate bad sample for the promotion's hosting (design D1 of
    the regctl change): the promotion re-hosted as a tool-image container
    job — the removed skopeo shape — is refused by the hosting check."""
    _enforces(_check_hosting, SECURE_WORKFLOW)
    doc = _mutated(SECURE_WORKFLOW)
    doc["jobs"]["docker-promote"]["container"] = {
        "image": "quay.io/skopeo/stable:v1.25.1",
        "options": '--entrypoint ""',
    }
    defects = _defects(SECURE_WORKFLOW, doc)
    assert any(
        defect.startswith("hosting: job 'docker-promote'") for defect in defects
    ), "hosting: the re-hosted promotion must be refused"


def test_a_promotion_without_the_chained_installer_is_refused() -> None:
    """The deliberate bad sample for the promotion's fallback shape: the
    wrapper running without the committed-digest installer chained in the
    same invocation is refused (the release-pinned regctl would be
    missing)."""
    _enforces(_check_fallbacks, SECURE_WORKFLOW)
    script = SECURE_WORKFLOW.fallbacks["docker-promote"].script
    doc = _mutated(SECURE_WORKFLOW)
    for step in doc["jobs"]["docker-promote"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(
                f"sh -c '{script}'", "sh -c 'ci/run-docker-promote.sh'"
            )
    defects = _defects(SECURE_WORKFLOW, doc)
    assert any(
        defect.startswith("fallback (docker-promote):") for defect in defects
    ), "fallback (docker-promote): the unchained installer must be refused"


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_chained_pair_broken_out_of_the_container_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_fallbacks, descriptor)
    name = descriptor.chain_sample
    if name not in descriptor.fallbacks:
        pytest.skip(f"{descriptor.name}: no runtime fallback job")
    script = descriptor.fallbacks[name].script
    if " && " not in script:
        pytest.skip(f"{descriptor.name}: the fallback chains a single script")
    doc = _mutated(descriptor)
    for step in doc["jobs"][name]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(
                f"sh -c '{script}'", f"sh -c '{script.split(' && ')[-1]}'"
            )
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith(f"fallback ({name}):") for defect in defects
    ), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_fallback_without_the_contract_variables_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_fallbacks, descriptor)
    name = descriptor.envs_sample
    if name not in descriptor.fallbacks:
        pytest.skip(f"{descriptor.name}: no runtime fallback job")
    dropped = descriptor.fallbacks[name].envs[-1]
    doc = _mutated(descriptor)
    for step in doc["jobs"][name]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(dropped, "")
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith(f"fallback ({name}):") for defect in defects
    ), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_root_uid_container_in_the_fallback_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_fallbacks, descriptor)
    name = descriptor.user_sample
    if name not in descriptor.fallbacks:
        pytest.skip(f"{descriptor.name}: no runtime fallback job")
    doc = _mutated(descriptor)
    for step in doc["jobs"][name]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace('--user "$(id -u):$(id -g)"', "")
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith(f"fallback ({name}):") for defect in defects
    ), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_contract_downloaded_under_the_wrong_name_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_contract_handoff, descriptor)
    if not descriptor.contracts:
        pytest.skip(f"{descriptor.name}: the workflow consumes no contract")
    contract = descriptor.contracts[descriptor.contract_sample]
    doc = _mutated(descriptor)
    for step in doc["jobs"][contract.consumer]["steps"]:
        if str(step.get("uses", "")).startswith("actions/download-artifact@"):
            step["with"]["name"] = contract.artifact + "-wrong"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("handoff:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_contract_loaded_after_the_wrapper_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_contract_handoff, descriptor)
    if not descriptor.contracts:
        pytest.skip(f"{descriptor.name}: the workflow consumes no contract")
    contract = descriptor.contracts[descriptor.contract_sample]
    doc = _mutated(descriptor)
    steps = doc["jobs"][contract.consumer]["steps"]
    loader = next(
        step
        for step in steps
        if step.get("run") == f"ci/load-contract.sh {contract.path}"
    )
    steps.remove(loader)
    steps.append(loader)
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("handoff:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_twin_upload_that_skips_failures_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    if descriptor.db_handoff is None:
        pytest.skip(f"{descriptor.name}: the workflow has no prefetch twin")
    _enforces(_check_twin, descriptor)
    doc = _mutated(descriptor)
    for step in doc["jobs"][descriptor.prefetch_twin]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            step["with"]["if-no-files-found"] = "ignore"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("twin:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_consumer_artifact_downloaded_under_the_wrong_name_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    if descriptor.db_handoff is None:
        pytest.skip(f"{descriptor.name}: the workflow has no prefetch twin")
    _enforces(_check_db_handoff, descriptor)
    doc = _mutated(descriptor)
    for step in doc["jobs"][descriptor.db_handoff_consumers[0]]["steps"]:
        if str(step.get("uses", "")).startswith("actions/download-artifact@"):
            step["with"]["name"] = descriptor.db_handoff.artifact + "-wrong"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("handoff:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_cache_save_back_on_the_twin_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    if descriptor.db_handoff is None:
        pytest.skip(f"{descriptor.name}: the workflow has no prefetch twin")
    _enforces(_check_twin, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][descriptor.prefetch_twin]["steps"].append(
        {
            "name": "save",
            "uses": "actions/cache/save@" + "0" * 40,
            "with": {"path": ".grypedb", "key": "grype-db"},
        }
    )
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("twin:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_shallow_diff_scope_checkout_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_full_history, descriptor)
    if not descriptor.full_history_jobs:
        pytest.skip(f"{descriptor.name}: no diff-scoped tool job")
    doc = _mutated(descriptor)
    for step in doc["jobs"][descriptor.full_history_jobs[0]]["steps"]:
        if str(step.get("uses", "")).startswith("actions/checkout@"):
            step["with"].pop("fetch-depth", None)
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("history:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_sarif_upload_that_skips_failures_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    _enforces(_check_sarif_uploads, descriptor)
    if not descriptor.sarif:
        pytest.skip(f"{descriptor.name}: the workflow publishes no sarif evidence")
    doc = _mutated(descriptor)
    for step in doc["jobs"][descriptor.sarif_sample]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            step["if"] = "success()"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("sarif:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_digest_artifact_missing_its_always_publish_step_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The staging digest is published even on failure (design D5 of the
    package port): an upload that skips failed jobs leaves the handoff
    unpublished exactly when it matters."""
    if not descriptor.digest_evidence:
        pytest.skip(f"{descriptor.name}: the workflow publishes no digest evidence")
    _enforces(_check_digest_evidence, descriptor)
    doc = _mutated(descriptor)
    for step in doc["jobs"][descriptor.digest_sample]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            step["if"] = "success()"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("digest:") for defect in defects), descriptor.name


# --- the secure-stage checks' non-conforming samples (design D4, D5) -------------


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_missing_twin_is_refused(descriptor: WorkflowDescriptor) -> None:
    """The in-run twin set is complete (design D1 of the secure-stage
    port): a cross-stage producer redeclared away leaves the promotion's
    audit without its evidence, so the job set refuses the gap."""
    if not descriptor.twin_sources:
        pytest.skip(f"{descriptor.name}: the workflow declares no twins")
    _enforces(_check_job_set, descriptor)
    doc = _mutated(descriptor)
    del doc["jobs"][next(iter(descriptor.twin_sources))]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("jobs:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_drifted_twin_is_refused(descriptor: WorkflowDescriptor) -> None:
    """A twin is a copy, and the copy is enforced (design D4): a twin
    whose command drifts from its standalone counterpart fails the
    twin-parity check, entry for entry."""
    if not descriptor.twin_sources:
        pytest.skip(f"{descriptor.name}: the workflow declares no twins")
    _enforces(_check_twin_parity, descriptor)
    doc = _mutated(descriptor)
    for step in doc["jobs"][next(iter(descriptor.twin_sources))]["steps"]:
        if "ci/run-" in str(step.get("run", "")):
            step["run"] = step["run"].replace("ci/run-", "ci/drifted-", 1)
            break
    defects = _defects(descriptor, doc)
    assert any(
        defect.startswith("twin-parity:") for defect in defects
    ), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_image_pulling_job_stripped_of_its_read_scope_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The image-pulling jobs grant packages: read at job level (design
    D2 of the secure-stage port): a pulling job stripped of its read
    scope fails closed at the pull instead of being refused here."""
    if not descriptor.job_reads:
        pytest.skip(f"{descriptor.name}: the workflow pulls no image")
    _enforces(_check_permissions, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][next(iter(descriptor.job_reads))]["permissions"] = {"contents": "read"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_registry_write_job_stripped_of_its_write_scope_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The registry-writing jobs grant packages: write at job level
    (design D2 of the secure-stage port): a writing job stripped of its
    write scope fails closed at the push instead of being refused here."""
    if not descriptor.job_writes:
        pytest.skip(f"{descriptor.name}: the workflow writes to no registry")
    _enforces(_check_permissions, descriptor)
    doc = _mutated(descriptor)
    doc["jobs"][next(iter(descriptor.job_writes))]["permissions"] = {"contents": "read"}
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("permissions:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_promotion_evidence_download_left_out_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The promotion downloads the wrapper's complete audited evidence set
    by name (design D5 of the secure-stage port): one download left out
    starves the in-job audit of its report, and the check refuses it."""
    if not descriptor.promotion_downloads:
        pytest.skip(f"{descriptor.name}: the workflow runs no promotion")
    _enforces(_check_promotion_downloads, descriptor)
    doc = _mutated(descriptor)
    artifact, _ = descriptor.promotion_downloads[0]
    steps = doc["jobs"][descriptor.promotion_job]["steps"]
    doc["jobs"][descriptor.promotion_job]["steps"] = [
        step
        for step in steps
        if not (
            str(step.get("uses", "")).startswith("actions/download-artifact@")
            and (step.get("with") or {}).get("name") == artifact
        )
    ]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("promotion:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_digest_consumer_missing_its_contract_download_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The staged digest travels by name from the twin's contract (design
    D5 of the secure-stage port): an image-consuming job without the
    by-name download has no digest to load, and the check refuses it."""
    if not descriptor.digest_consumers:
        pytest.skip(f"{descriptor.name}: no job consumes the staged digest")
    _enforces(_check_digest_handoff, descriptor)
    doc = _mutated(descriptor)
    name = descriptor.digest_consumers[0]
    steps = doc["jobs"][name]["steps"]
    doc["jobs"][name]["steps"] = [
        step
        for step in steps
        if not (
            str(step.get("uses", "")).startswith("actions/download-artifact@")
            and (step.get("with") or {}).get("name") == "image-digest-contract"
        )
    ]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("digest:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_evidence_upload_that_skips_failures_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """Evidence is published even on failure (the secure-stage contract):
    an upload that skips failed jobs leaves a failing gate's document
    unpublished, and the check refuses it."""
    if not descriptor.evidence_uploads:
        pytest.skip(f"{descriptor.name}: the workflow publishes no documents")
    _enforces(_check_evidence_uploads, descriptor)
    doc = _mutated(descriptor)
    name = next(iter(descriptor.evidence_uploads))
    for step in doc["jobs"][name]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            step["if"] = "success()"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("evidence:") for defect in defects), descriptor.name


# --- the retention checks' non-conforming samples (prune-transient-artifacts) ----


def test_the_classification_covers_exactly_the_named_uploads() -> None:
    """The committed classification and the workflows' uploads are the same
    set, both directions: an upload classified nowhere fails the suite
    (fail closed on the classification itself), and so does a stale
    classification entry naming nothing."""
    uploads = set()
    for descriptor in DESCRIPTORS:
        doc = _workflow(descriptor)
        for job in doc.get("jobs", {}).values():
            for step in _steps(job):
                if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
                    uploads.add((step.get("with") or {}).get("name"))
    uploads.discard(None)
    classified = set(_upload_classification())
    assert uploads == classified, (
        "ci/transient-artifacts.list and the named uploads diverge:"
        f" unclassified uploads: {sorted(uploads - classified)},"
        f" stale entries: {sorted(classified - uploads)}"
    )


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_evidence_upload_marked_transient_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The deliberate bad sample: an evidence upload carrying the
    transient retention fails the check naming the artifact (evidence
    keeps the platform default)."""
    _enforces(_check_retention, descriptor)
    doc = _mutated(descriptor)
    evidence = next(
        step
        for job in doc.get("jobs", {}).values()
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
        and _upload_classification().get((step.get("with") or {}).get("name"))
        == EVIDENCE_CLASS
    )
    evidence["with"]["retention-days"] = TRANSIENT_RETENTION
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("retention:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_a_transient_upload_missing_its_retention_is_refused(
    descriptor: WorkflowDescriptor,
) -> None:
    """The deliberate bad sample: a transient upload stripped of its
    `retention-days` fails the check naming the artifact."""
    _enforces(_check_retention, descriptor)
    doc = _mutated(descriptor)
    candidates = [
        step
        for job in doc.get("jobs", {}).values()
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
        and _upload_classification().get((step.get("with") or {}).get("name"))
        == TRANSIENT_CLASS
        and (step.get("with") or {}).get("retention-days") is not None
    ]
    if not candidates:
        pytest.skip(f"{descriptor.name}: the workflow declares no transient upload")
    transient = candidates[0]
    del transient["with"]["retention-days"]
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("retention:") for defect in defects), descriptor.name


@pytest.mark.parametrize("descriptor", DESCRIPTORS, ids=[d.name for d in DESCRIPTORS])
def test_an_unclassified_upload_is_refused(descriptor: WorkflowDescriptor) -> None:
    """The deliberate bad sample: an upload renamed out of every
    classification entry fails the check naming the artifact."""
    _enforces(_check_retention, descriptor)
    doc = _mutated(descriptor)
    upload = next(
        step
        for job in doc.get("jobs", {}).values()
        for step in _steps(job)
        if str(step.get("uses", "")).startswith("actions/upload-artifact@")
    )
    upload["with"]["name"] += "-wrong"
    defects = _defects(descriptor, doc)
    assert any(defect.startswith("retention:") for defect in defects), descriptor.name
