# Design

## Context

See `proposal.md` — Why, and `specs/build-toolchain/spec.md` — Requirements.
The existing state this design builds on:

- The GitLab adapter works end to end: a root `.gitlab-ci.yml` (stages,
  image variables, includes, auto-cancel) plus job modules under
  `ci/templates/`; the `check` module runs `lint`, `secrets-prepare`,
  `secrets`, `check-digests`, `grype-db`, `iac-prepare`, `iac`.
- Gate logic is provider-agnostic and hermetically tested: preparations
  are stdlib-only Python on `PYTHON_IMAGE` (`ci/gates/secrets.py`,
  `ci/gates/iac.py`, `ci/gates/check_digests.py`) writing dotenv
  contracts; execution wrappers (`ci/run-secrets.sh`, `ci/run-iac.sh`,
  `ci/grype-db.sh`, `ci/install-grype.sh`) hold no policy; `ci/lib.sh`
  provides the fail-closed helpers. GitLab injects contracts natively
  (`artifacts: reports: dotenv`); GitHub Actions has no native
  equivalent.
- Single source of image identity: `ci/tool-images.env`
  (`NODE_IMAGE` node:26.13.1-bookworm-slim@sha256:0042e17d…98c9,
  `KINGFISHER_IMAGE` ghcr.io/mongodb/kingfisher:2.6.0@sha256:6752e35…8111,
  `TRIVY_IMAGE` aquasec/trivy:0.76.2@sha256:6fa071e…36a6,
  `ALPINE_IMAGE` alpine:3.24.2@sha256:294b68…77e6,
  `PYTHON_IMAGE` python:3.13-slim@sha256:168d3a5…82a7), consumed by the
  GitLab root `variables:` block. Node is the LTS major 26 (26.13.1),
  pnpm 12.21.0, Grype's installed release 0.122.1
  (`ci/tool-versions.list`), the Semgrep rules commit
  311ca4e9ba59d700624539bf658e3d29b134ee77, `check-jsonschema` 0.39.0
  (pipx, mise). Adapter thinness is enforced by
  `test/gates/test_adapter_wiring.py` (PyYAML 6.0.3, pinned in
  `requirements.txt`) and the repository-owned Semgrep image-pinning rule
  `ci/semgrep/pipeline-images.yml`.
- Two platform facts drive decisions below: (a) `check-jsonschema` ships
  a vendored GitHub-workflow schema, so the same pinned tool validates
  both adapters; (b) GitHub's runner executes JS actions through a
  bind-mounted glibc node and drives `run:` steps with bash, so it
  cannot host musl-based or bash-less images as job containers (open
  runner issues; the pinned Alpine base is exactly that).

## Goals / Non-Goals

**Goals**

- One GitHub workflow mirroring the GitLab check stage job-for-job, with
  byte-identical gate commands, the same pinned images, and zero gate
  logic in the YAML.
- Every new piece of enforcement covers the second adapter exactly as
  the first: image pinning, schema validation, wiring tests.
- Local/CI parity untouched: hooks, mise pins, and the pnpm surface stay
  the only local interface.

**Non-Goals (design-level)**

- No new gate, tool, image, or blocking policy — the change reuses what
  exists; nothing about verdicts is re-decided.
- No build/package/secure stages on GitHub, no GHCR, no OIDC, no
  repository secrets; those land in later changes (D11 fixes their
  boundary only).
- No workflow_call/reusable-workflow indirection, no matrix builds, no
  third-party actions.

## Decisions

### D1. Adapter boundary: one workflow file, job-for-job mirror

Provider-specific files: `.gitlab-ci.yml` + `ci/templates/*.yml` (GitLab),
`.github/workflows/check.yml` + `ci/load-contract.sh` (GitHub; the loader
is provider plumbing, tagged as such in its header). Provider-agnostic
and reused unchanged: `ci/gates/*`, `ci/run-*.sh`, `ci/install-*.sh`,
`ci/grype-db.sh`, `ci/lib.sh`, `ci/baseline-commit.sh`,
`ci/tool-images.env`, `ci/tool-versions.list`, the pnpm scripts. The
workflow mirrors `ci/templates/check.yml` job-for-job (same seven names,
same commands, same dependency edges) instead of splitting per job.
*Rejected:* one workflow per job (seven files of ceremony for one stage)
and generating both adapters from a shared source (a generation step is
new supply-chain surface; duplication between thin adapters is cheaper
to review than a tool to keep them in sync).

### D2. Images: literal pinned references in `container:`, env block for the runtime invocation

GitHub resolves `container:` before any step runs, and it rejects the `env`
context in `jobs.<id>.container.image` (measured at the first push,
2026-12-03: `Unrecognized named-value: 'env'` on every container line). So
the container-hosted jobs carry the literal `tag@sha256` reference from
`ci/tool-images.env`, and the single-source guarantee is enforced by the
wiring suite instead of by an env reference: the test asserts each job's
container image equals the pinned entry of the variable the job maps to,
entry-for-entry — the same enforcement that keeps the GitLab root variables
block honest. The workflow-level `env:` block carries only the image a run
step invokes through the container runtime (`ALPINE_IMAGE`, the grype-db
fallback), where a shell variable works. A digest refresh updates
`ci/tool-images.env`, the GitLab root block, and the workflow — its env block
and container literals — in one reviewable change; the README names them.
*Rejected:* the `vars` context (operator-maintained repository
configuration: the pinned identity would live outside the repository); the
D3 fallback for every job (no container jobs at all — a heavier invocation
for every gate); parsing `tool-images.env` at runtime (impossible before
steps run).

### D3. Container hosting: `container:` where the runner can host the image, container-runtime fallback where it cannot

Default mapping: a job whose pinned image hosts the runner's job shell
runs as a `container:` job with the pinned reference and, where the
image's entrypoint is the tool (Trivy), `options:
--entrypoint ""` — the direct twin of GitLab's `entrypoint: [""]`.
Known exceptions, all measured: the `grype-db` job's `ALPINE_IMAGE`
(alpine:3.24.2) is musl-based and ships no bash, so it cannot be a job
container at all; and the `secrets` job's Kingfisher image cannot be
hosted either — measured on the first real run (2026-12-03): the image's
container user cannot write the runner's file-commands directory, and
the in-container checkout dies with `EACCES` on
`_runner_file_commands/save_state`. Both jobs run on the pinned
GitHub-hosted runner and execute the same digest-pinned image through
the container runtime in one invocation, with the image's entrypoint
cleared (the twin of GitLab's `entrypoint: [""]` — the Kingfisher
entrypoint IS the tool and swallows the first `sh` otherwise), the
committed scripts chained inside it unchanged (`ci/install-grype.sh`
then `ci/grype-db.sh`; `ci/run-secrets.sh` with the contract variables
passed in by name), the workspace mounted read-only and only the
directories the job must write mounted read-write over it — the scanner
never writes into the project, which even improves on the GitLab
container form. Three measured accommodations make the writes work: the
writable directories are pre-created runner-owned before the invocation
(a cache-restore miss leaves no directory, and docker would create the
mount point root-owned, unwritable by the runner uid — measured),
the report directory is opened for the image's own uid
(`mkdir -p reports && chmod 0777 reports` — Kingfisher's `app` user
writes the SARIF through the mount), and the grype-db container runs as
the runner's own uid with grype installed through a writable bin mount
(measured: grype creates its database directory 700-root, which the
runner-side cache tar of actions/cache cannot read; as the runner's uid
the cache is runner-owned and the tar succeeds — `/usr/local/bin` is
empty in the pinned base and already on its PATH, so the wrapper finds
the binary unchanged). Whether `iac` (Trivy image) can stay a
`container:` job is measured too: it runs (2026-12-03). The wiring tests
freeze every one of these forms.
*Rejected:* a derived image with bash baked in (breaks the pinned
identity), `gcompat`-style patching of the pinned base (mutates the
image the digest promises), and abandoning the pinned base (violates the
digest contract).

### D4. Contract transport: named artifacts + a fail-closed loader

GitLab injects dotenv reports natively; GitHub's equivalent of "inject as
job variables" is `$GITHUB_ENV`, so the preparation uploads its contract
(`reports/secrets.env`, `reports/iac.env`) as a named artifact, the
consuming job downloads it, and a new committed loader `ci/load-contract.sh`
appends each single-line `KEY=VALUE` to `$GITHUB_ENV` — the platform
parses that file as data, and the contract is never sourced, evaluated,
or `export`-ed by shell logic. The loader fails closed naming the
missing artifact, and fails closed naming any line that is not
single-line `KEY=VALUE` data; it holds no flag, threshold, or verdict,
and the wrappers keep consuming quoted variables exactly as GitLab does.
*Rejected:* per-key `jobs.<id>.outputs` (static key duplication in YAML
plus inline parsing logic in the adapter), third-party dotenv-to-env
actions (unpinned supply-chain surface), and `set -a; . file` (sourcing
violates the contracts-are-data requirement).

### D5. Baseline: a context expression, the twin of GitLab's declared variable

`secrets-prepare` declares
`env: BASELINE_COMMIT: ${{ github.event.pull_request.base.sha }}` — the
same shape as GitLab's `variables: BASELINE_COMMIT:
$CI_MERGE_REQUEST_DIFF_BASE_SHA`. On push events the expression is empty
and the preparation scans the full history, exactly as it does outside
GitLab MRs. `base.sha` is the target branch's head rather than the
merge-base, so the scan may over-cover; over-coverage is the accepted
safe direction (it scans more, never less — the same trade-off the
GitLab design accepted for shallow clones).
*Rejected:* a step calling `ci/baseline-commit.sh` into `$GITHUB_ENV`
(computed assignment inline in the adapter, and it would force
`fetch-depth: 0` on every run).

### D6. Least privilege and a pinned action set

Workflow-level `permissions: contents: read`, no job-level permissions,
triggers `push` + `pull_request` only, `pull_request_target` never used,
no `secrets` context anywhere: fork PRs run the checks with the
platform's read-only token and no secret access, which is the whole
threat model for a check stage that executes PR code. Runner:
`runs-on: ubuntu-24.04` pinned (never `ubuntu-latest`, a floating tag).
Actions are the mutable-tag problem again, so each is pinned by full
commit SHA — `actions/checkout` (v7 major; `persist-credentials:
false`), `actions/upload-artifact` (v7 major), `actions/download-artifact`
(v8 major), `actions/cache` (v6 major; bumped from v4 after the first
run, 2026-12-03: the v4 release targets Node 20 and the runner warns
while forcing Node 24, and v6.1.0 targets Node 24 natively) — resolved
against the official repositories at implementation, exactly as image
digests are, with the refresh procedure in the README. *Rejected:*
`pull_request_target` with fork guards (nothing privileged exists to
justify it), write scopes (nothing publishes), and tag references for
actions (mutable).

### D7. Concurrency: newer runs win; failure-cancellation is a documented deviation

`concurrency: { group: "${{ github.workflow }}-${{ github.ref }}",
cancel-in-progress: true }` mirrors GitLab's
`on_new_commit: interruptible` (and needs no operator project setting,
unlike GitLab's "Auto-cancel redundant pipelines"). GitLab's
`on_job_failure: all` — cancel every running job as soon as one fails —
has no GitHub Actions equivalent; a failing job marks the run failed but
in-flight siblings run to completion. Accepted for the check stage (its
jobs are cheap; the heavy jobs are in later stages) rather than pulling
in a third-party cancel action. *Rejected:* third-party cancel-workflow
actions (supply-chain surface for behavior the needs graph already
bounds).

### D8. Caches: the same three entries, the same keys

`actions/cache` (SHA-pinned) replaces GitLab's `cache:` with the same
semantics: `.pnpm-store` keyed on `pnpm-lock.yaml` (the `.node` parity;
the Node setup steps — `npm install --global pnpm@12.21.0`, store-dir
inside the project, frozen `pnpm ci` — are identical to `.node`),
`.tarball-cache` keyed on `ci/tool-versions.list` (`grype-release`
parity), and `.grypedb` under a fixed key. The 18-hour freshness window
stays where it is: `ci/grype-db.sh` owns the stamp logic, and the cache
is transport only.

### D9. Schema validation: the same pinned tool, the vendored workflow schema

The pre-commit hook gains a `github-workflow-schema` command: glob
`.github/workflows/*.yml`, `mise exec -- check-jsonschema
--builtin-schema vendor.github-workflows {staged_files}` — offline, fail
closed, naming the offending keys, exactly like the `gitlab-ci-schema`
command beside it. *Rejected:* actionlint (a new tool for checks the
vendored schema already covers offline; introducing it is not justified
by this stage).

### D10. Testing strategy: unit / integration / e2e

- **Unit (hermetic, `pnpm test:py`):** the loader's fail-closed cases —
  valid contract exported as data, missing file named, malformed line
  named, never sourced (`$GITHUB_ENV` pointed at a temp file); the
  Semgrep rule's GitHub-workflow bad samples (a bare-tag `container:`
  line is refused, an env reference passes) beside the existing GitLab
  samples; schema validation offline.
- **Integration (hermetic, `pnpm test:py`):** a new
  `test/gates/test_github_adapter_wiring.py` parses
  `.github/workflows/check.yml` with PyYAML and enforces the contract —
  job-for-job parity with `ci/templates/check.yml` (same names, same
  commands), single `ci/` call per gate step, the env block matches
  `ci/tool-images.env` entry-for-entry, permissions exactly
  `contents: read`, no `pull_request_target` and no `secrets` context,
  the `needs` edges, the `BASELINE_COMMIT` declaration on
  `secrets-prepare`, the concurrency block, `persist-credentials:
  false` on every checkout — plus non-conforming in-memory samples that
  must fail each check, the twin of `test_adapter_wiring.py`.
- **E2E (not hermetic, by definition):** one real run on GitHub (the
  operator pushes the branch) proves the wiring — container hosting per
  D3, the artifact handoff, the concurrency behavior. The hermetic suite
  proves the fail-closed paths; the run proves the plumbing, the same
  split the GitLab adapter used.

### D11. OIDC: boundary fixed, nothing wired

The check stage authenticates nothing, so the workflow requests no
`id-token` permission. The later GitHub stages (GHCR push, promotion)
will exchange GitHub's OIDC token: issuer
`https://token.actions.githubusercontent.com`, audience the GitHub owner
endpoint, subject narrowed to this repository and the default-branch ref
(resolving, at wire time, whether the repository's subject uses the
pre- or post-2026 immutable-ID form); a failed exchange fails the job
closed with no static credential fallback. This change ships none of it —
no secret, no `id-token: write`, no registry reference.

## Risks / Trade-offs

- [The runner cannot host Kingfisher/Trivy containers either (musl or
  bash-less)] → D3's runtime fallback already covers it; the first real
  run decides per job and the wiring tests freeze the result.
- [Contract artifacts are downloaded by the wrong job or collide in
  names] → one artifact name per contract, download-by-name only, wiring
  tests assert the preparation→consumer pairing.
- [A container literal or the env block drifts from `ci/tool-images.env`]
  → the entry-for-entry wiring test, the same enforcement pattern that
  keeps the GitLab root block honest.
- [Adapter logic creeps into the workflow over time] → the wiring tests
  and the no-inline-policy token scan run in every pre-push and CI gate
  run, for both adapters.
- [Push and pull_request double-run open PRs] → parity with GitLab's
  branch+MR double pipelines; accepted, bounded by the per-ref
  concurrency group.
- [A pinned action is compromised] → first-party actions only, pinned by
  full SHA, four in total; a bump is an explicit reviewable change.

## Migration Plan

1. Red-green the loader (`ci/load-contract.sh`) with its hermetic cases.
2. Red-green the workflow (`check.yml`) against the new wiring tests,
   then land the Semgrep-rule extension and the lefthook schema command.
3. Update `README.md` (workflow section, operator notes — none needed
   beyond the pinned runner — action-SHA refresh procedure).
4. Full suite (`pnpm lint`, `lint:py`, `typecheck`, `test`, `build`,
   `test:py`) plus one observed GitHub run.
5. Rollback: a single `git revert` — no data, schema, product, or
   GitLab-pipeline change; both adapters coexist at every step.

## Open Questions

- None open for the check stage: the hosting forms are all measured and
  frozen (`secrets` and `grype-db` on the D3 runtime fallback with the
  measured accommodations, `iac` measured as a `container:` job,
  2026-12-03). The remaining observation is only the wiring's steady state
  (the SARIF artifacts downloadable, a second push canceling the in-flight
  run).
- The exact commit SHAs of the four actions are resolved when the
  workflow file is written (majors: checkout v7, upload-artifact v7,
  download-artifact v8, cache v6 after the first run's Node-20 deprecation
  warning); resolution does not change the approach.
