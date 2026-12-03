# Spec Delta

## ADDED Requirements

### Requirement: The GitHub check workflow mirrors the GitLab check stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's check stage: one job per check-stage job (`lint`,
`secrets-prepare`, `secrets`, `check-digests`, `grype-db`, `iac-prepare`,
`iac`), each running the identical command its GitLab counterpart runs,
scheduled by the same dependency edges, with its SARIF evidence published
even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab check-stage template
- **THEN** every job's command is the identical pnpm script, gate-module call through the pinned interpreter, or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** each gate job needs exactly its preparation job and no other, and every job without an upstream dependency starts at run start, exactly as the GitLab `needs:` graph declares

#### Scenario: A failed preparation prevents its tool job
- **WHEN** a preparation job (`secrets-prepare`, `iac-prepare`) exits non-zero
- **THEN** the gate job that needs it never runs and the workflow run fails

#### Scenario: A blocking verdict fails the run
- **WHEN** the IaC gate's verdict pass exits 1 (a CRITICAL/HIGH configuration finding no ignore-file entry covers)
- **THEN** the `iac` job fails, the workflow run fails, and `reports/trivy-iac.sarif` is still published as an artifact

#### Scenario: A record-mode finding reports without failing
- **WHEN** the secrets gate exits its findings code in its record mode with a written report
- **THEN** the `secrets` job passes and `reports/kingfisher.sarif` is published as an artifact, while a Kingfisher scan error, or a findings exit with no report, fails the job

### Requirement: The workflow token is least-privilege and fork-safe
The workflow SHALL grant its run token least privilege: workflow-level
`contents: read` and no other scope at workflow or job level. It SHALL
trigger only on push and pull_request events, SHALL NOT use
`pull_request_target`, and SHALL reference no repository secret, so a
fork's pull request runs unprivileged with no secret access.

#### Scenario: Read-only token everywhere
- **WHEN** the workflow files are parsed
- **THEN** workflow-level permissions are exactly `contents: read` and no job declares any permission of its own

#### Scenario: No pwn-request trigger
- **WHEN** the workflow files are parsed
- **THEN** the triggers are push and pull_request only, and no trigger, job, or step uses `pull_request_target`

#### Scenario: No secret is referenced
- **WHEN** the workflow files are parsed
- **THEN** no job or step references the repository secrets context

### Requirement: Contracts travel between jobs as data on GitHub
Each preparation's dotenv contract SHALL travel as a named workflow
artifact to the job that needs it, where a committed loader turns its
single-line `KEY=VALUE` data into job environment variables without
sourcing or evaluating the file. The loader SHALL fail closed on a
missing or malformed contract, and SHALL carry no gate flag, threshold,
or exit-code mapping of its own.

#### Scenario: Contract values become job variables
- **WHEN** the loader runs on a downloaded contract file
- **THEN** every `KEY=VALUE` pair becomes an environment variable visible to the job's following steps, and the file is never executed as shell code

#### Scenario: Missing contract fails closed
- **WHEN** the loader runs and no contract file exists at the expected path
- **THEN** it exits non-zero naming the missing artifact, no value is exported, and the gate's tool is never invoked

#### Scenario: Malformed line fails closed
- **WHEN** the contract file holds a line that is not single-line `KEY=VALUE` data (a value with a line break, a line without `=`)
- **THEN** the loader exits non-zero naming the offending line and exports nothing

#### Scenario: The loader holds no policy
- **WHEN** the loader is inspected
- **THEN** it names no tool flag, severity threshold, or blocking mode, and references contract values only as quoted variables

### Requirement: Every job runs in its pinned image
Every workflow job SHALL run its gates inside the same digest-pinned
image its GitLab counterpart uses, declared as the identical entry of
`ci/tool-images.env`: a literal reference for the container-hosted jobs
(the platform rejects the `env` context in `container.image`), and the
workflow-level `env` variable for the image invoked through the container
runtime. The wiring suite SHALL enforce the parity entry-for-entry.
Where GitHub's runner cannot host that image as a job container (a musl
base or a shell the runner cannot drive), the job SHALL execute the same
image through the container runtime on the runner, with the committed
scripts running inside it unchanged.

#### Scenario: Single source of image identity
- **WHEN** the workflow's image declarations are compared with `ci/tool-images.env`
- **THEN** every container image is the identical pinned entry of the variable its job maps to, the workflow's env block matches the pinned file exactly, and the workflow declares no image variable without a pinned entry

#### Scenario: Gates execute inside the pinned image
- **WHEN** a job whose pinned image cannot host the runner's job shell runs
- **THEN** the job runs on the GitHub-hosted runner, invokes the same pinned env reference through the container runtime, and the committed scripts execute inside that container — no gate ever runs outside a pinned image

#### Scenario: Pinned images pass
- **WHEN** every workflow job's image reference is the pinned entry (a literal or a workflow env variable)
- **THEN** the image-pinning rule reports no finding for the workflow

### Requirement: Newer runs cancel outdated ones
The workflow SHALL declare a concurrency group unique per ref with
cancel-in-progress enabled, so a newer run on the same ref cancels the
outdated in-progress run, mirroring the GitLab adapter's auto-cancel
decision.

#### Scenario: The concurrency declaration is enforced offline
- **WHEN** the workflow files are parsed
- **THEN** the workflow declares a per-ref concurrency group with `cancel-in-progress: true`, and a newer run on the same ref cancels the outdated in-progress run

### Requirement: GitHub adapter wiring is enforced by hermetic tests
A hermetic test suite SHALL parse the workflow files and enforce the
adapter contract: job-for-job parity with the GitLab check template,
single-command gate steps, env-image parity with the pinned file,
least-privilege permissions, the declared baseline variable on the
diff-scoped preparation, and the concurrency declaration.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a job that inlines a tool flag, a bare-tag container reference, a write permission, a preparation missing its declared baseline variable)
- **THEN** the suite fails naming the defect

## MODIFIED Requirements

### Requirement: Provider adapter boundary
The pipeline configuration SHALL be a thin provider adapter per CI
provider — GitLab (`.gitlab-ci.yml` plus job modules under
`ci/templates/`), GitHub (workflow files under `.github/workflows/`) —
that wires jobs to the provider-agnostic scripts under `ci/` and to the
pnpm scripts and carries no scan, gate, or threshold logic of its own.
Wiring a new provider SHALL require adding that provider's adapter
files; it MAY extend the shared guards' coverage of adapter files (the
image-pinning rule's patterns, the schema check's globs, the wiring
tests) and MAY add policy-free provider-plumbing helpers under `ci/`.
It SHALL NOT change the gate modules, execution wrappers, installers, or
the pnpm command surface.

#### Scenario: YAML holds no gate logic
- **WHEN** `.gitlab-ci.yml` is inspected
- **THEN** every scanning or gating step it runs is a call to a script under `ci/` or a pnpm script, and no severity threshold, exit-code mapping, or scanner invocation is written inline in the YAML

#### Scenario: Gates are the same commands used locally
- **WHEN** the pipeline runs the lint, test, secret, or analysis gate
- **THEN** it invokes the same `pnpm` script or `ci/` script the local hooks invoke, with no provider-specific variant

#### Scenario: The second adapter reuses the same files unchanged
- **WHEN** the GitHub workflow is inspected
- **THEN** every gate step is the identical command the GitLab adapter and the local hooks run, and no `ci/` gate module, wrapper, or installer was modified or duplicated for GitHub

#### Scenario: Wiring a provider extends the guards, never the gates
- **WHEN** a change wires a new CI provider
- **THEN** the shared guards' coverage extends to that provider's adapter files, and no gate module, execution wrapper, installer, or pnpm script changes in the same change

### Requirement: Adapter schema is validated before commit
Every provider adapter SHALL be validated against its platform's schema
in the pre-commit hook: a staged file matching `*gitlab-ci*.yml` or
`ci/templates/*.yml` against the pinned `check-jsonschema` builtin
`vendor.gitlab-ci` schema, and a staged file under `.github/workflows/`
against the same pinned `check-jsonschema` builtin `vendor.github-workflows`
schema. The checks SHALL run offline and SHALL block the commit on any
schema error, naming the offending keys.

#### Scenario: Valid adapter commits
- **WHEN** a staged `*gitlab-ci*.yml` file conforms to the GitLab CI schema
- **THEN** the check exits 0 and the commit proceeds

#### Scenario: Invalid adapter blocks the commit
- **WHEN** a staged `*gitlab-ci*.yml` file has an unknown top-level job key or a malformed job field
- **THEN** the check exits non-zero, names the offending keys, and the commit aborts

#### Scenario: Valid workflow commits
- **WHEN** a staged `.github/workflows/*.yml` file conforms to the vendored GitHub-workflow schema
- **THEN** the check exits 0 and the commit proceeds

#### Scenario: Invalid workflow blocks the commit
- **WHEN** a staged `.github/workflows/*.yml` file declares an unknown job key or a malformed step field
- **THEN** the check exits non-zero, names the offending keys, and the commit aborts

#### Scenario: Non-matching files skip the check
- **WHEN** only files that match neither adapter's glob are staged
- **THEN** no schema check runs

### Requirement: Adapter images are digest-checked
Every image reference the pipelines pull SHALL be an immutable
`tag@sha256` identity, in every form either adapter declares: GitLab
`image:` lines (inline and `name:` mapping) and GitHub job container or
runtime-invoked image references. The check is a repository-owned
Semgrep rule (`ci/semgrep/pipeline-images.yml`) added as a second config
to the existing SAST gate, so the hook and CI enforce it identically.
A variable reference (`$VAR` on GitLab, a workflow env reference on
GitHub) is accepted because the root `variables:` block / the
workflow-level `env:` block carries the pinned digest. A bare or
floating tag SHALL fail the gate.

#### Scenario: Bare pipeline image is rejected
- **WHEN** the pipeline or an include declares an `image:` (inline or `name:` form) with a bare or floating tag
- **THEN** the SAST gate exits non-zero and the finding names `gitlab-ci-image-tag-digest`

#### Scenario: Pinned or variable images pass
- **WHEN** every `image:` is `tag@sha256` or references a variable
- **THEN** the rule reports no finding and the gate exits 0

#### Scenario: A job key is not an image line
- **WHEN** a job whose name contains `image` (for example `image-build:`) has no `image:` key
- **THEN** the rule reports no finding

#### Scenario: Bare workflow container image is rejected
- **WHEN** a workflow declares a job container image (or a runtime-invoked image) with a bare or floating tag
- **THEN** the SAST gate exits non-zero and the finding names the image-pinning rule

### Requirement: Node jobs share a frozen-install template
Every Node.js job SHALL pull its environment from its provider's single
shared Node setup — the GitLab hidden template (`.node` with `extends:`),
the GitHub workflow's shared install steps — which installs the pinned
pnpm, keeps the pnpm store inside the project, and runs a frozen install
against the committed lockfile, with a cache keyed on that lockfile.
Scanner jobs, shell-only guards, and Python gate jobs SHALL NOT run the
Node setup, so they never install Node dependencies.

#### Scenario: Node job installs before running
- **WHEN** a Node job (lint, build, test) runs on a clean runner
- **THEN** it installs the pinned pnpm and installs dependencies from the lockfile before its command runs

#### Scenario: Scanner and guard jobs skip the install
- **WHEN** the secret, analysis, image-guard, or Python gate jobs run
- **THEN** they do not extend `.node` and start no Node dependency install

#### Scenario: The Node setup is identical on both providers
- **WHEN** the GitLab `.node` template and the GitHub Node setup are compared
- **THEN** they install the same pinned pnpm version and run the same frozen install against the committed lockfile, and only the workflow's Node job runs them

### Requirement: Dependency-driven pipeline scheduling
The pipeline SHALL declare stages as grouping only — a checks group (lint,
secrets, check-digests, the configuration scan, the vulnerability-database
prefetch), a build-and-test group (build, tests, the gate-logic test job,
SAST, SCA), an image group (image build), and a security group (supply-chain,
promotion) — and each job SHALL belong to exactly one of them. A gate's
contract-preparation job SHALL sit in the same group as the gate it prepares.
Scheduling SHALL be driven by declared dependencies: every job SHALL declare
its needs, a job SHALL start when every job it needs has succeeded, and no job
SHALL wait for a job it does not need. The image build chain SHALL start at
pipeline start, so the image is staged while the analysis gates still run.

#### Scenario: Unrelated jobs run in parallel
- **WHEN** the pipeline starts with the cheap gates, the analysis gates, and the image build chain all pending
- **THEN** every job without an unmet dependency starts immediately, and no job waits for unrelated jobs to finish first

#### Scenario: The image build starts at pipeline start
- **WHEN** the pipeline starts
- **THEN** the image build preparation job starts immediately, and the staged image exists before the analysis gates have all finished

#### Scenario: Stage order is enforced
- **WHEN** a gate fails
- **THEN** the jobs that need it do not run and the pipeline fails
- **AND** on a provider whose platform supports failure-driven cancellation (GitLab's auto-cancel) every job still running is canceled as soon as the failure happens; GitHub Actions has no platform equivalent, and the deviation is documented in the GitHub adapter's design

#### Scenario: Every job has a stage
- **WHEN** the pipeline files are parsed
- **THEN** every declared job names one of the declared stages and no job is left in a default stage

#### Scenario: The Grype prefetch precedes the supply-chain job
- **WHEN** the pipeline graph is inspected
- **THEN** the `grype-db` prefetch job is a declared need of the dependency-scan preparation and of the supply-chain matcher preparation
