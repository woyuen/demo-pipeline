# Spec Delta

## ADDED Requirements

### Requirement: The GitHub secure workflow mirrors the GitLab secure stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's secure stage: one job per secure-stage job (`cbom-repo`,
`cbom-image`, `cbom-merge-prepare`, `cbom-merge`, `supply-chain-sbom`,
`supply-chain-vex-prepare`, `supply-chain-vex`, `supply-chain-sign-prepare`,
`supply-chain-sign`, `docker-promote`), each running the identical committed
command its GitLab counterpart runs, scheduled by the same dependency edges,
with its evidence published even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab secure-stage template
- **THEN** every job's command is the identical gate-module call through the pinned interpreter or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** each secure-stage job needs exactly the jobs its GitLab counterpart needs — the image CBOM scan and the SBOM catalogue need the image build, the CBOM merge preparation needs both CBOM passes, the VEX and signing chains need their predecessors, and the promotion needs the image build, the SBOM, the VEX, and the signing jobs — and every job without an upstream dependency starts at run start, exactly as the GitLab `needs:` graph declares

#### Scenario: The registry mapping uses the per-job platform token
- **WHEN** the registry-authenticated jobs' environments are inspected
- **THEN** the registry variables are mapped to the platform registry — the registry address, the literal lowercase image path of this repository, the actor as the user, and the per-job workflow token as the password — and no repository secret is referenced anywhere

#### Scenario: A blocking image-scan verdict fails the run
- **WHEN** the image-scan matcher exits its blocking code (a CRITICAL/HIGH finding in the staged image no committed VEX statement justifies)
- **THEN** the matcher job fails, the workflow run fails, and its vulnerability reports and the applied OpenVEX are still published as named artifacts

#### Scenario: A non-blocking image-scan verdict reports without failing
- **WHEN** the image-scan matcher exits 0 with findings below the blocking severity (MEDIUM/LOW)
- **THEN** the matcher job passes and its reports are published as named artifacts, while a scan error, or a blocking exit with no report written, fails the job

#### Scenario: The promotion audits the complete in-run evidence set
- **WHEN** the promotion job runs
- **THEN** every report its committed wrapper audits — the four analysis SARIFs, the SBOM in SPDX and CycloneDX plus the native catalogue, the matched vulnerability reports and the applied OpenVEX, the merged CBOM, the public signing key, the four attestation bundles, and the recorded image digest — is present and non-empty in `reports/`, downloaded by name from this run's jobs, and a missing or empty report fails the promotion before the registry is contacted

#### Scenario: The published reference names the scanned digest
- **WHEN** the promotion succeeds
- **THEN** the immutable commit-SHA tag names exactly the digest the run recorded and every scan consumed, and the registry-retained digest of the published tag is recorded as evidence — a mismatch at either end fails the promotion closed

#### Scenario: Evidence is published even on failure
- **WHEN** any secure-stage job fails after producing a document
- **THEN** that document is still published as a named artifact of the run

#### Scenario: A fork's pull request fails the promotion closed
- **WHEN** a fork's pull request runs the secure workflow
- **THEN** the read-only token fails the image-build twin's registry authentication, the analysis twins still run and publish their evidence, the digest and signing chains never start, and the promotion never runs

### Requirement: The secure workflow redeclares its cross-stage producers in-run
The secure workflow SHALL declare its own twins of every cross-stage producer
its promotion audits: the image build (staging push and digest recording),
the vulnerability-database prefetch, and the four analysis-gate pairs. Each
twin SHALL run the identical command its standalone-workflow counterpart
runs, and no job of the secure workflow SHALL consume an artifact of another
workflow run.

#### Scenario: The in-run producer set is complete
- **WHEN** the secure workflow's job set is parsed
- **THEN** it declares the image build, the database prefetch, and the four analysis-gate pairs (preparation and execution each), alongside the ten secure-stage jobs, and no other extra job

#### Scenario: The twins hold no policy of their own
- **WHEN** a twin job is inspected
- **THEN** its command is the identical pnpm script, gate-module call, or committed `ci/` wrapper its standalone-workflow counterpart runs, it carries the same dependency edges as its standalone counterpart, and it declares no threshold, flag, or verdict of its own

#### Scenario: The promotion needs exactly its audited producers
- **WHEN** the secure workflow's dependency graph is inspected
- **THEN** the promotion needs the image build, the four analysis twins, and the secure-stage jobs its GitLab counterpart needs, so a failed producer prevents the promotion from running

#### Scenario: The digest travels by name from the twin
- **WHEN** the image-consuming jobs (the image CBOM scan, the SBOM catalogue, the image-scan preparation, the signing preparation, the promotion) run
- **THEN** they load the recorded digest from the image-build twin's named artifacts through the committed loader as data, never a staging tag and never an artifact of another run

#### Scenario: The database travels by name from the twin
- **WHEN** the image-scan preparation and matcher run
- **THEN** they read the vulnerability database from the prefetch twin's named, run-scoped artifact, and the prefetch is a declared need of both

## MODIFIED Requirements

### Requirement: The workflow token is least-privilege and fork-safe
Every GitHub workflow SHALL grant its run token least privilege:
workflow-level `contents: read` and no other scope at workflow level. The
exceptions SHALL be job-scoped only: a job that writes to the platform
registry — the image build, the signing driver, the promotion — MAY grant
itself `packages: write` at job level, a job that pulls the staged image from
it — the image CBOM scan, the SBOM catalogue — MAY grant itself `packages:
read` at job level, and no other job SHALL declare any permission of its
own. Workflows SHALL trigger only on push and pull_request events, SHALL NOT
use `pull_request_target`, and SHALL reference no repository secret — the
registry password is the per-job platform token, not a stored secret — so a
fork's pull request runs unprivileged: its read-only token fails the
registry-writing jobs closed.

#### Scenario: Read-only token everywhere
- **WHEN** the workflow files are parsed
- **THEN** workflow-level permissions are exactly `contents: read`, every job outside the registry-writing and image-pulling exceptions declares no permission of its own, each registry-writing job declares exactly `contents: read` plus `packages: write` at job level, and each image-pulling job declares exactly `contents: read` plus `packages: read` at job level

#### Scenario: No pwn-request trigger
- **WHEN** the workflow files are parsed
- **THEN** the triggers are push and pull_request only, and no trigger, job, or step uses `pull_request_target`

#### Scenario: No secret is referenced
- **WHEN** the workflow files are parsed
- **THEN** no job or step references the repository secrets context; the registry password reaches the job as the per-job platform token mapped into the wrapper's environment variable

### Requirement: GitHub adapter wiring is enforced by hermetic tests
A hermetic test suite SHALL parse the workflow files and enforce the
adapter contract: job-for-job parity with the GitLab template each workflow
mirrors (the check template for the check workflow, the build template for
the build workflow, the package template for the package workflow, the
secure template for the secure workflow), single-command gate steps,
env-image parity with the pinned file, least-privilege permissions including
the job-scoped registry writes and the image-pulling jobs' scoped read, the
declared baseline variable on the diff-scoped preparation, the prefetch
needs of the database consumers, the in-run redeclaration of every
cross-stage producer the secure workflow's promotion audits, the by-name
evidence downloads of the promotion, the concurrency declaration, and the
digest evidence published even on failure.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a job that inlines a tool flag, a bare-tag container reference, a permission outside the job-scoped registry exceptions, a preparation missing its declared baseline variable, a database consumer missing its prefetch need, a digest artifact missing its always-publish step, a missing cross-stage producer twin, a promotion evidence download left out)
- **THEN** the suite fails naming the defect
