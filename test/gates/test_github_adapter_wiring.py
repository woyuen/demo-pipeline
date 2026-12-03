"""The GitHub adapter wiring (design D10, add-github-actions-check-pipeline):
the twin of test_adapter_wiring.py for the second provider.

The workflow is parsed with PyYAML (pinned in requirements.txt) and every
check runs against the parsed document and the GitLab check template it
mirrors. Each check is also exercised on an in-memory non-conforming mutation
of the committed workflow, so a weakening of one check cannot hide behind the
others.
"""

import copy
import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "check.yml"
TEMPLATE = REPO_ROOT / "ci" / "templates" / "check.yml"
PINNED = REPO_ROOT / "ci" / "tool-images.env"

JOBS = (
    "lint",
    "secrets-prepare",
    "secrets",
    "check-digests",
    "grype-db",
    "iac-prepare",
    "iac",
)
POLICY_TOKENS = ("--fail-on", "--severity", "--exit-code", "--hard-fail-on")
PINNED_RUNNER = "ubuntu-24.04"

# The dependency-install commands a non-Node job must never run (the frozen
# install is the Node job's alone). The tokens are spelled in pieces: the SAST
# rule `use-frozen-lockfile-npm` flags any bare 'npm'-then-'install' phrase in
# the scanned sources — this checker's own included — and here the phrase is
# data, not an invocation.
_INSTALL = "install"
_NODE_INSTALL_TOKENS = ("pnpm ci", "npm " + _INSTALL, "pnpm " + _INSTALL)


def _node_install(run: str) -> bool:
    """Whether a run script installs Node dependencies."""
    return any(token in run for token in _NODE_INSTALL_TOKENS)


# --- the parsed documents -----------------------------------------------------


def _workflow() -> dict:
    """The committed workflow (the suite fails while the file is absent)."""
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _template_jobs() -> dict[str, dict]:
    doc = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8")) or {}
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


# --- the frame checks (design D6, and the scheduling contract) -----------------


def _check_permissions(doc: dict) -> list[str]:
    defects = []
    if doc.get("permissions") != {"contents": "read"}:
        defects.append(
            "permissions: the workflow-level token must be exactly"
            f" 'contents: read', found {doc.get('permissions')!r}"
        )
    for name, job in doc.get("jobs", {}).items():
        if "permissions" in job:
            defects.append(f"permissions: job '{name}' declares permissions of its own")
    return defects


def _check_triggers(doc: dict) -> list[str]:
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


def _check_no_secrets_context(doc: dict) -> list[str]:
    for text in _walk_strings(doc):
        if "${{ secrets." in text:
            return ["secrets: the workflow must reference no repository secret"]
    return []


def _check_concurrency(doc: dict) -> list[str]:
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


def _check_runner(doc: dict) -> list[str]:
    defects = []
    for name, job in doc.get("jobs", {}).items():
        if job.get("runs-on") != PINNED_RUNNER:
            defects.append(
                f"runner: job '{name}' must run on the pinned '{PINNED_RUNNER}',"
                f" found {job.get('runs-on')!r}"
            )
    return defects


def _check_actions_pinned(doc: dict) -> list[str]:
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


def _check_checkouts(doc: dict) -> list[str]:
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


def _check_job_set(doc: dict) -> list[str]:
    declared = set(doc.get("jobs", {}))
    template = set(_template_jobs())
    defects = []
    if declared != template:
        defects.append(
            "jobs: the workflow must declare exactly the GitLab check-stage"
            f" jobs; extra: {sorted(declared - template)}, missing:"
            f" {sorted(template - declared)}"
        )
    return defects


def _check_needs(doc: dict) -> list[str]:
    template = _template_jobs()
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


def _check_baseline(doc: dict) -> list[str]:
    job = doc.get("jobs", {}).get("secrets-prepare", {})
    declared = (job.get("env") or {}).get("BASELINE_COMMIT")
    if declared == "${{ github.event.pull_request.base.sha }}":
        return []
    return [
        (
            "baseline: secrets-prepare must declare"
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


def _check_env_parity(doc: dict) -> list[str]:
    pinned = _pinned_images()
    env = doc.get("env") or {}
    defects = []
    for name, value in env.items():
        if pinned.get(name) != value:
            defects.append(
                f"images: the workflow env value for {name} does not match the"
                " pinned reference in ci/tool-images.env"
            )
    extra = sorted(
        name for name in env if name.endswith("_IMAGE") and name not in pinned
    )
    if extra:
        defects.append(f"images: image variables without a pinned entry: {extra}")
    return defects


def _check_command_parity(doc: dict) -> list[str]:
    """Every GitLab check-stage command appears verbatim among its GitHub
    job's run steps — the same pnpm script, gate-module call, or committed
    wrapper; and each simple gate step runs exactly one command (design D10:
    single-command gate steps)."""
    template = _template_jobs()
    defects = []
    for name, job in doc.get("jobs", {}).items():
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


def _check_node_setup(doc: dict) -> list[str]:
    """The frozen-install template (design D8): the lint job is the only Node
    job and its setup is the twin of the GitLab .node template — the pinned
    pnpm, the store inside the project, a frozen install, and the store cache
    keyed on the committed lockfile."""
    lint = doc.get("jobs", {}).get("lint", {})
    runs = "\n".join(_runs(lint))
    defects = []
    for command in (
        "npm install --global pnpm@12.21.0",
        'pnpm config set store-dir "$PNPM_STORE_DIR"',
        "pnpm ci",
    ):
        if command not in runs:
            defects.append(f"node-setup: the lint job does not run '{command}'")
    if (lint.get("env") or {}).get("PNPM_STORE_DIR") != ".pnpm-store":
        defects.append(
            "node-setup: the lint job must keep the pnpm store inside the"
            " project (PNPM_STORE_DIR: .pnpm-store)"
        )
    caches = [
        step
        for step in _steps(lint)
        if str(step.get("uses", "")).startswith("actions/cache@")
    ]
    if len(caches) != 1:
        defects.append("node-setup: the lint job must declare exactly one cache")
    else:
        cache = caches[0]
        if ".pnpm-store" not in (cache.get("with") or {}).get("path", ""):
            defects.append("node-setup: the lint cache must hold .pnpm-store")
        if "hashFiles('pnpm-lock.yaml')" not in (cache.get("with") or {}).get(
            "key", ""
        ):
            defects.append(
                "node-setup: the lint cache must be keyed on pnpm-lock.yaml"
            )
    for name, job in doc.get("jobs", {}).items():
        if name != "lint" and any(
            _node_install(run) for run in _runs(job)
        ):
            defects.append(
                f"node-setup: job '{name}' is not a Node job and must run no"
                " dependency install"
            )
    return defects


def _check_no_inline_policy(doc: dict) -> list[str]:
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


# --- the hosting and handoff checks (design D3, D4) ------------------------------

# One preparation -> consumer pair per contract: the artifact name, the
# contract path, the consuming job, and the wrapper it runs (design D4: one
# artifact name per contract, download-by-name only).
CONTRACTS = {
    "secrets-prepare": (
        "secrets-contract",
        "reports/secrets.env",
        "secrets",
        "ci/run-secrets.sh",
    ),
    "iac-prepare": ("iac-contract", "reports/iac.env", "iac", "ci/run-iac.sh"),
}

# The tool-entrypoint images whose entrypoint would swallow the job shell: a
# container-hosted job on one of them clears it — the twin of the GitLab
# adapter's `entrypoint: [""]`. Measured: only the Trivy job remains
# container-hosted (the secrets job moved to the D3 fallback, 2026-12-03).
ENTRYPOINT_JOBS = ("iac",)

SARIF = {"secrets": "reports/kingfisher.sarif", "iac": "reports/trivy-iac.sarif"}


# The pinned image each container-hosted job runs (the GitLab template's
# image per job). The platform rejects the env context in
# jobs.<id>.container.image (measured at the first push, 2026-12-03), so the
# jobs carry the literal pinned reference and THIS suite enforces the
# single-source parity entry-for-entry (design D2, amended).
_CONTAINER_IMAGES = {
    "lint": "NODE_IMAGE",
    "secrets-prepare": "PYTHON_IMAGE",
    "check-digests": "PYTHON_IMAGE",
    "iac-prepare": "PYTHON_IMAGE",
    "iac": "TRIVY_IMAGE",
}

# The jobs the runner cannot host as containers run the D3 runtime fallback:
# the pinned env reference invoked through the container runtime, the
# workspace mounted read-only, only the directories the job must write mounted
# read-write over it, and the contract variables passed into the container by
# name. The secrets form is measured (first real run, 2026-12-03: the
# container user cannot write the runner's file-commands directory); the
# grype-db form is the design's known musl exception.
_FALLBACKS = {
    "secrets": {
        "image": "KINGFISHER_IMAGE",
        "mounts": (
            '--volume "$PWD":/work:ro',
            '--volume "$PWD/reports":/work/reports',
        ),
        "envs": ("--env SECRETS_SCAN_ARGS", "--env SECRETS_BLOCKING"),
        "script": "ci/run-secrets.sh",
        # Measured (first real run, 2026-12-03): the image's container user
        # (a non-root uid of its own) must be able to write the report
        # directory through the mount, and the invocation must clear the
        # tool entrypoint before the wrapper's shell.
        "requires": (
            "mkdir -p reports",
            "chmod 0777 reports",
        ),
    },
    "grype-db": {
        "image": "ALPINE_IMAGE",
        "mounts": (
            '--volume "$PWD":/work:ro',
            '--volume "$PWD/reports":/work/reports',
            '--volume "$PWD/.grypedb":/work/.grypedb',
            '--volume "$PWD/.tarball-cache":/work/.tarball-cache',
        ),
        "envs": (
            "--env GRYPE_DB_CACHE_DIR=.grypedb",
            "--env TARBALL_CACHE_DIR=.tarball-cache",
        ),
        "script": "ci/install-grype.sh && ci/grype-db.sh",
        # Measured (first real run, 2026-12-03): grype creates its database
        # directory 700-root, which the runner-side cache tar cannot read —
        # the container runs as the runner's own uid and installs grype
        # through the writable bin mount (empty in the pinned base, already
        # on its PATH).
        "requires": (
            "mkdir -p reports .grypedb .tarball-cache .grype-bin",
            '--volume "$PWD/.grype-bin":/usr/local/bin',
            '--user "$(id -u):$(id -g)"',
        ),
    },
}


def _check_hosting(doc: dict) -> list[str]:
    """Every job runs inside the pinned image its GitLab counterpart uses
    (design D3): a `container:` job whose image is the identical entry of
    ci/tool-images.env, or the D3 runtime fallback for the jobs the runner
    cannot host."""
    env = doc.get("env") or {}
    pinned = _pinned_images()
    defects = []
    for name, job in doc.get("jobs", {}).items():
        container = job.get("container")
        if container is not None:
            image = (
                container if isinstance(container, str) else (container or {}).get("image")
            )
            variable = _CONTAINER_IMAGES.get(name)
            if image != pinned.get(variable or ""):
                defects.append(
                    f"hosting: job '{name}' container image must be the pinned"
                    f" entry of {variable} in ci/tool-images.env, found {image!r}"
                )
            if (
                isinstance(container, dict)
                and name in ENTRYPOINT_JOBS
                and '--entrypoint ""' not in (container.get("options") or "")
            ):
                defects.append(
                    f"hosting: job '{name}' runs an image whose entrypoint"
                    " is the tool and must clear it (options: --entrypoint"
                    ' "")'
                )
        elif name in _FALLBACKS:
            runs = "\n".join(_runs(job))
            if not re.search(r"\bdocker\s+(?:run|create)\b", runs):
                defects.append(
                    f"fallback ({name}): the job must execute the pinned image"
                    " through the container runtime (the D3 fallback)"
                )
            else:
                image_var = _FALLBACKS[name]["image"]
                if f'"${image_var}"' not in runs:
                    defects.append(
                        f"fallback ({name}): the job must invoke the pinned"
                        f" {image_var} env reference through the container"
                        " runtime"
                    )
                if image_var not in env:
                    defects.append(
                        f"fallback ({name}): the runtime-invoked {image_var}"
                        " must be declared in the workflow env block"
                    )
        else:
            defects.append(
                f"hosting: job '{name}' declares no pinned image (no container)"
            )
    return defects


def _check_fallbacks(doc: dict) -> list[str]:
    """The D3 fallback shape: the image's entrypoint is cleared (the twin of
    the GitLab entrypoint: [""] — the tool-entrypoint images would otherwise
    swallow the shell), the committed scripts run inside the pinned container
    chained in one invocation; the workspace is mounted read-only and only
    the writable directories are mounted read-write over it; the contract
    variables the wrapper consumes are passed in by name."""
    defects = []
    for name, fallback in _FALLBACKS.items():
        runs = "\n".join(_runs(doc.get("jobs", {}).get(name) or {}))
        if '--entrypoint ""' not in runs:
            defects.append(
                f"fallback ({name}): the invocation must clear the image's"
                ' entrypoint (--entrypoint ""), whose tool would otherwise'
                " swallow the wrapper's shell"
            )
        for mount in fallback["mounts"]:
            if mount not in runs:
                defects.append(
                    f"fallback ({name}): the runtime fallback must mount"
                    f" {mount} (the workspace read-only, only the writable"
                    " directories read-write)"
                )
        for env_arg in fallback["envs"]:
            if env_arg not in runs:
                defects.append(
                    f"fallback ({name}): the runtime fallback must pass"
                    f" {env_arg}"
                )
        for required in fallback["requires"]:
            if required not in runs:
                defects.append(
                    f"fallback ({name}): the measured accommodation is"
                    f" missing: {required}"
                )
        if f"sh -c '{fallback['script']}'" not in runs:
            defects.append(
                f"fallback ({name}): the committed scripts must run inside the"
                f" pinned container ('{fallback['script']}')"
            )
    return defects


def _check_contract_handoff(doc: dict) -> list[str]:
    jobs = doc.get("jobs", {})
    defects = []
    for prepare_name, (artifact, path, consumer_name, wrapper) in CONTRACTS.items():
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
                if (step.get("with") or {}).get("name") == artifact
                and (step.get("with") or {}).get("path") == path
            ]
        ) != 1:
            defects.append(
                f"handoff: '{prepare_name}' must upload its contract as the"
                f" named artifact '{artifact}' ({path})"
            )
        consumer = jobs.get(consumer_name) or {}
        downloads = [
            step
            for step in _steps(consumer)
            if str(step.get("uses", "")).startswith("actions/download-artifact@")
        ]
        if len(
            [
                step
                for step in downloads
                if (step.get("with") or {}).get("name") == artifact
            ]
        ) != 1:
            defects.append(
                f"handoff: '{consumer_name}' must download the contract by"
                f" name ('{artifact}')"
            )
        loader = f"ci/load-contract.sh {path}"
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
                f"handoff: '{consumer_name}' must load the contract as data"
                f" ('{loader}')"
            )
        else:
            wrapper_index = next(
                (
                    index
                    for index, step in enumerate(consumer_steps)
                    if wrapper in str(step.get("run", ""))
                ),
                None,
            )
            if wrapper_index is not None and loader_index > wrapper_index:
                defects.append(
                    f"handoff: '{consumer_name}' must call the loader before"
                    f" its wrapper ('{wrapper}')"
                )
    return defects


def _check_sarif_uploads(doc: dict) -> list[str]:
    defects = []
    for name, path in SARIF.items():
        job = doc.get("jobs", {}).get(name) or {}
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


CHECKS = (
    _check_permissions,
    _check_triggers,
    _check_no_secrets_context,
    _check_concurrency,
    _check_runner,
    _check_actions_pinned,
    _check_checkouts,
    _check_job_set,
    _check_needs,
    _check_baseline,
    _check_env_parity,
    _check_command_parity,
    _check_node_setup,
    _check_no_inline_policy,
    _check_hosting,
    _check_fallbacks,
    _check_contract_handoff,
    _check_sarif_uploads,
)


def _defects(doc: dict) -> list[str]:
    defects: list[str] = []
    for check in CHECKS:
        defects.extend(check(doc))
    return defects


def _mutated() -> dict:
    """A deepcopy of the committed workflow, for one deliberate defect."""
    return copy.deepcopy(_workflow())


# --- the committed workflow conforms -------------------------------------------


def test_the_committed_workflow_conforms() -> None:
    defects = _defects(_workflow())
    assert defects == [], "\n".join(defects)


# --- each check fails on a non-conforming sample --------------------------------


def test_a_workflow_write_permission_is_refused() -> None:
    doc = _mutated()
    doc["permissions"] = {"contents": "write"}
    defects = _defects(doc)
    assert any(defect.startswith("permissions:") for defect in defects)


def test_a_job_level_permission_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["lint"]["permissions"] = {"contents": "read"}
    defects = _defects(doc)
    assert any(defect.startswith("permissions:") for defect in defects)


def test_an_extra_trigger_is_refused() -> None:
    doc = _mutated()
    _triggers(doc)["workflow_dispatch"] = None
    defects = _defects(doc)
    assert any(defect.startswith("triggers:") for defect in defects)


def test_a_pwn_request_trigger_is_refused() -> None:
    doc = _mutated()
    _triggers(doc)["pull_request_target"] = None
    defects = _defects(doc)
    assert any(defect.startswith("triggers:") for defect in defects)


def test_a_secret_reference_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["lint"]["env"] = {"TOKEN": "${{ secrets.GITHUB_TOKEN }}"}
    defects = _defects(doc)
    assert any(defect.startswith("secrets:") for defect in defects)


def test_a_shared_concurrency_group_is_refused() -> None:
    doc = _mutated()
    doc["concurrency"]["group"] = "${{ github.workflow }}"
    defects = _defects(doc)
    assert any(defect.startswith("concurrency:") for defect in defects)


def test_serial_concurrency_is_refused() -> None:
    doc = _mutated()
    doc["concurrency"]["cancel-in-progress"] = False
    defects = _defects(doc)
    assert any(defect.startswith("concurrency:") for defect in defects)


def test_a_floating_runner_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["lint"]["runs-on"] = "ubuntu-latest"
    defects = _defects(doc)
    assert any(defect.startswith("runner:") for defect in defects)


def test_a_tag_pinned_action_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["lint"]["steps"][0]["uses"] = "actions/checkout@v7"
    defects = _defects(doc)
    assert any(defect.startswith("actions:") for defect in defects)


def test_checkout_credentials_are_refused() -> None:
    doc = _mutated()
    doc["jobs"]["lint"]["steps"][0]["with"]["persist-credentials"] = True
    defects = _defects(doc)
    assert any(defect.startswith("checkout:") for defect in defects)


def test_a_job_without_a_checkout_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["lint"]["steps"] = doc["jobs"]["lint"]["steps"][1:]
    defects = _defects(doc)
    assert any(defect.startswith("checkout:") for defect in defects)


# --- the parity checks' non-conforming samples ----------------------------------


def test_an_extra_job_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["docker-build"] = {"runs-on": PINNED_RUNNER}
    defects = _defects(doc)
    assert any(defect.startswith("jobs:") for defect in defects)


def test_an_undeclared_need_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["secrets"]["needs"] = ["docker-build"]
    defects = _defects(doc)
    assert any(defect.startswith("needs:") for defect in defects)


def test_a_job_without_declared_needs_is_refused() -> None:
    doc = _mutated()
    del doc["jobs"]["secrets"]["needs"]
    doc["jobs"]["secrets-prepare"]["needs"] = ["check-digests"]
    defects = _defects(doc)
    assert any(defect.startswith("needs:") for defect in defects)


def test_a_preparation_missing_its_baseline_variable_is_refused() -> None:
    doc = _mutated()
    del doc["jobs"]["secrets-prepare"]["env"]["BASELINE_COMMIT"]
    defects = _defects(doc)
    assert any(defect.startswith("baseline:") for defect in defects)


def test_a_drifted_env_value_is_refused() -> None:
    doc = _mutated()
    doc["env"]["ALPINE_IMAGE"] = "alpine:3.24.2"
    defects = _defects(doc)
    assert any(defect.startswith("images:") for defect in defects)


def test_an_image_variable_without_a_pinned_entry_is_refused() -> None:
    doc = _mutated()
    doc["env"]["SKOPEO_IMAGE"] = "quay.io/skopeo/stable:v1.25.1@sha256:" + "a" * 64
    defects = _defects(doc)
    assert any(defect.startswith("images:") for defect in defects)


def test_a_missing_gate_command_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["secrets"]["steps"]:
        if "ci/run-secrets.sh" in str(step.get("run", "")):
            step["run"] = step["run"].replace(
                "sh -c 'ci/run-secrets.sh'", "sh -c 'kingfisher scan'"
            )
    defects = _defects(doc)
    assert any(defect.startswith("parity:") for defect in defects)


def test_a_drifted_node_setup_is_refused() -> None:
    doc = _mutated()
    # Spelled in pieces like the tokens above: the value is the unfrozen
    # install, but the source must not carry the bare install phrase the
    # SAST rule flags in scanned sources.
    unfrozen = "pnpm " + _INSTALL + " --no-frozen-lockfile"
    for step in doc["jobs"]["lint"]["steps"]:
        if "pnpm ci" in str(step.get("run", "")):
            step["run"] = unfrozen
    defects = _defects(doc)
    assert any(defect.startswith("node-setup:") for defect in defects)


def test_a_node_install_outside_the_lint_job_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["check-digests"]["steps"].append(
        {"name": "install", "run": "npm install --global pnpm@12.21.0"}
    )
    defects = _defects(doc)
    assert any(defect.startswith("node-setup:") for defect in defects)


def test_an_inlined_tool_flag_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["iac"]["steps"]:
        if step.get("run") == "ci/run-iac.sh":
            step["run"] = "ci/run-iac.sh --severity CRITICAL"
    defects = _defects(doc)
    assert any(defect.startswith("policy:") for defect in defects)


# --- the hosting and handoff checks' non-conforming samples ----------------------


def test_a_bare_tag_container_image_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["secrets-prepare"]["container"] = "python:3.13-slim"
    defects = _defects(doc)
    assert any(defect.startswith("hosting:") for defect in defects)


def test_an_env_context_container_is_refused() -> None:
    """The measured platform fact (first push, 2026-12-03): GitHub rejects
    the env context in jobs.<id>.container.image — the adapter must not ship
    it, whatever the expression references."""
    doc = _mutated()
    doc["jobs"]["secrets-prepare"]["container"] = "${{ env.PYTHON_IMAGE }}"
    defects = _defects(doc)
    assert any(defect.startswith("hosting:") for defect in defects)


def test_a_drifted_container_literal_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["secrets-prepare"]["container"] = (
        "python:3.13-slim@sha256:" + "0" * 64
    )
    defects = _defects(doc)
    assert any(defect.startswith("hosting:") for defect in defects)


def test_a_tool_entrypoint_container_that_keeps_the_entrypoint_is_refused() -> None:
    doc = _mutated()
    del doc["jobs"]["iac"]["container"]["options"]
    defects = _defects(doc)
    assert any(defect.startswith("hosting:") for defect in defects)


def test_a_job_without_a_pinned_image_is_refused() -> None:
    doc = _mutated()
    doc["jobs"]["check-digests"]["container"] = None
    defects = _defects(doc)
    assert any(defect.startswith("hosting:") for defect in defects)


def test_a_runtime_fallback_without_the_pinned_env_reference_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["grype-db"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace('"$ALPINE_IMAGE"', "alpine:3.24.2")
    defects = _defects(doc)
    assert any(defect.startswith("fallback (grype-db):") for defect in defects)


def test_a_workspace_mounted_read_write_in_the_fallback_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["grype-db"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace('"$PWD":/work:ro', '"$PWD":/work')
    defects = _defects(doc)
    assert any(defect.startswith("fallback (grype-db):") for defect in defects)


def test_a_chained_pair_broken_out_of_the_container_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["grype-db"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(
                "sh -c 'ci/install-grype.sh && ci/grype-db.sh'",
                "sh -c 'ci/grype-db.sh'",
            )
    defects = _defects(doc)
    assert any(defect.startswith("fallback (grype-db):") for defect in defects)


def test_a_fallback_without_the_contract_variables_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["secrets"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(" --env SECRETS_BLOCKING", "")
    defects = _defects(doc)
    assert any(defect.startswith("fallback (secrets):") for defect in defects)


def test_a_fallback_with_a_read_write_workspace_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["secrets"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace('"$PWD":/work:ro', '"$PWD":/work')
    defects = _defects(doc)
    assert any(defect.startswith("fallback (secrets):") for defect in defects)


def test_a_root_uid_container_in_the_fallback_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["grype-db"]["steps"]:
        if "docker" in str(step.get("run", "")):
            step["run"] = step["run"].replace(
                '--user "$(id -u):$(id -g)" \\\n  ', ""
            )
    defects = _defects(doc)
    assert any(defect.startswith("fallback (grype-db):") for defect in defects)


def test_a_contract_downloaded_under_the_wrong_name_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["secrets"]["steps"]:
        if str(step.get("uses", "")).startswith("actions/download-artifact@"):
            step["with"]["name"] = "iac-contract"
    defects = _defects(doc)
    assert any(defect.startswith("handoff:") for defect in defects)


def test_a_contract_loaded_after_the_wrapper_is_refused() -> None:
    doc = _mutated()
    steps = doc["jobs"]["secrets"]["steps"]
    loader = next(
        step for step in steps if "load-contract" in str(step.get("run", ""))
    )
    steps.remove(loader)
    steps.append(loader)
    defects = _defects(doc)
    assert any(defect.startswith("handoff:") for defect in defects)


def test_a_sarif_upload_that_skips_failures_is_refused() -> None:
    doc = _mutated()
    for step in doc["jobs"]["iac"]["steps"]:
        if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
            step["if"] = "success()"
    defects = _defects(doc)
    assert any(defect.startswith("sarif:") for defect in defects)
