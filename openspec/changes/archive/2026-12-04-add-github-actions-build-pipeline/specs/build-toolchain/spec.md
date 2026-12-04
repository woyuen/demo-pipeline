# Spec Delta

## ADDED Requirements

### Requirement: The GitHub build workflow mirrors the GitLab build stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's build stage: one job per build-stage job (`build`, `test`,
`gate-logic`, `sast-prepare`, `sast`, `sca-prepare`, `sca`), each running the
identical command its GitLab counterpart runs, scheduled by the same
dependency edges, with its evidence published even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab build-stage template
- **THEN** every job's command is the identical pnpm script, gate-module call through the pinned interpreter, or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** each gate job needs exactly its preparation job and no other, the dependency-scan preparation additionally needs the workflow's own prefetch job, and every job without an upstream dependency starts at run start, exactly as the GitLab `needs:` graph declares

#### Scenario: A failed preparation prevents its tool job
- **WHEN** a preparation job (`sast-prepare`, `sca-prepare`) exits non-zero
- **THEN** the gate job that needs it never runs and the workflow run fails

#### Scenario: A blocking SAST verdict fails the run
- **WHEN** the SAST pass exits 1 (a finding the committed blocking configuration flags)
- **THEN** the `sast` job fails, the workflow run fails, and `reports/semgrep.sarif` is still published as an artifact

#### Scenario: A clean SAST pass reports without failing
- **WHEN** the SAST pass exits 0 (no finding within the diff-scoped baseline)
- **THEN** the `sast` job passes and `reports/semgrep.sarif` is published as an artifact, while a Semgrep error (exit 2 or above) fails the job

#### Scenario: A blocking SCA verdict fails the run
- **WHEN** the SCA pass exits 2 (a CRITICAL/HIGH dependency finding no committed VEX statement justifies)
- **THEN** the `sca` job fails, the workflow run fails, and `reports/grype-sca.json` and `reports/grype-sca.sarif` are still published as artifacts

#### Scenario: A non-blocking SCA verdict reports without failing
- **WHEN** the SCA pass exits 0 with findings below the blocking severity (MEDIUM/LOW)
- **THEN** the `sca` job passes and both reports are published as artifacts, while a scan error, or a blocking exit with no report written, fails the job

### Requirement: The vulnerability-database prefetch is declared per workflow
On GitHub Actions a job's dependencies SHALL be declared within its own
workflow. Every workflow whose jobs consume the vulnerability database SHALL
declare the database prefetch as a need within that workflow, so the prefetch
precedes the consuming preparations exactly as the single-pipeline graph does
on GitLab.

#### Scenario: The prefetch is a declared need within the workflow
- **WHEN** the build workflow's dependency graph is inspected
- **THEN** the dependency-scan preparation needs the workflow's own prefetch job, and the scan job needs both that prefetch and its preparation

#### Scenario: A failed prefetch fails the workflow closed
- **WHEN** the workflow's prefetch job fails
- **THEN** the dependency-scan preparation and the scan job never run and the workflow run fails

#### Scenario: The twin prefetch is transport only
- **WHEN** the workflow's prefetch job is inspected
- **THEN** it runs the identical prefetch script the check workflow's job runs, holds no severity threshold or other gate policy of its own, and applies no verdict

## MODIFIED Requirements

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
On GitHub Actions each workflow file is its own scheduling universe — one
workflow per GitLab stage — and a workflow whose jobs consume the
vulnerability database declares the prefetch within itself.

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
- **THEN** every job declared by the GitLab adapter names one of the declared stages and no job is left in a default stage, and every job declared by a GitHub workflow belongs to the one stage that workflow mirrors

#### Scenario: The Grype prefetch precedes the supply-chain job
- **WHEN** the pipeline graph is inspected
- **THEN** the `grype-db` prefetch job is a declared need of the dependency-scan preparation and of the supply-chain matcher preparation — on GitLab through the single pipeline graph, on GitHub through the prefetch each consuming workflow declares as a need within itself

### Requirement: Vulnerability database is prefetched once and cached for 18 hours

The pipeline SHALL run a database prefetch job ahead of the vulnerability
gates — one per pipeline run on GitLab, one per workflow run on GitHub, both
consuming the same cache entry — that downloads the Grype vulnerability
database and caches the result for at most 18 hours, so the database is
downloaded only when the cache entry is older than that window or missing.
Both Grype gates — the dependency scan and the supply-chain matcher — SHALL
consume the prefetched cache and SHALL NOT download a database themselves.
The configuration scan is unaffected and does not consume the vulnerability
database.

#### Scenario: Fresh cache skips the download
- **WHEN** the prefetch job runs and a cache entry younger than 18 hours exists
- **THEN** it reuses the cached database and performs no download

#### Scenario: Stale or missing cache downloads
- **WHEN** the prefetch job runs with no cache entry, or an entry older than 18 hours
- **THEN** it downloads the database and refreshes the cache

#### Scenario: SCA consumes the prefetched cache
- **WHEN** the dependency scan runs after the prefetch job
- **THEN** it reads the database from the prefetched cache location and downloads nothing

#### Scenario: The matcher consumes the prefetched cache
- **WHEN** the supply-chain matcher runs after the prefetch job
- **THEN** it reads the database from the prefetched cache location and downloads nothing

#### Scenario: The per-workflow prefetch reuses the shared cache
- **WHEN** a workflow's prefetch job runs while a cache entry younger than 18 hours already exists
- **THEN** that prefetch performs no download and its consuming gates read the shared cached database

#### Scenario: Failed prefetch fails closed
- **WHEN** the prefetch job cannot produce a usable database, or a consuming gate is handed a cache location that holds none
- **THEN** the pipeline fails and the consuming gate reports the missing database instead of passing as clean

### Requirement: The workflow token is least-privilege and fork-safe
Every GitHub workflow SHALL grant its run token least privilege:
workflow-level `contents: read` and no other scope at workflow or job level.
It SHALL trigger only on push and pull_request events, SHALL NOT use
`pull_request_target`, and SHALL reference no repository secret, so a fork's
pull request runs unprivileged with no secret access.

#### Scenario: Read-only token everywhere
- **WHEN** the workflow files are parsed
- **THEN** workflow-level permissions are exactly `contents: read` and no job declares any permission of its own

#### Scenario: No pwn-request trigger
- **WHEN** the workflow files are parsed
- **THEN** the triggers are push and pull_request only, and no trigger, job, or step uses `pull_request_target`

#### Scenario: No secret is referenced
- **WHEN** the workflow files are parsed
- **THEN** no job or step references the repository secrets context

### Requirement: GitHub adapter wiring is enforced by hermetic tests
A hermetic test suite SHALL parse the workflow files and enforce the
adapter contract: job-for-job parity with the GitLab template each workflow
mirrors (the check template for the check workflow, the build template for
the build workflow), single-command gate steps, env-image parity with the
pinned file, least-privilege permissions, the declared baseline variable on
the diff-scoped preparation, the prefetch needs of the database consumers,
and the concurrency declaration.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a job that inlines a tool flag, a bare-tag container reference, a write permission, a preparation missing its declared baseline variable, a database consumer missing its prefetch need)
- **THEN** the suite fails naming the defect
