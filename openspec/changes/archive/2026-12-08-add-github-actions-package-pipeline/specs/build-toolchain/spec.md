# Spec Delta

## ADDED Requirements

### Requirement: The GitHub package workflow mirrors the GitLab package stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's package stage: one job per package-stage job (`docker-build`),
running the identical committed build wrapper its GitLab counterpart runs,
with no upstream dependency so it starts at run start. The staging push
SHALL target the platform's own registry with the per-job workflow token
mapped into the build wrapper's registry variables; the digest evidence
SHALL be published as named artifacts even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab package-stage template
- **THEN** the one job's command is the identical committed `ci/` wrapper, and no tool flag, threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** `docker-build` declares no upstream dependency and starts at run start, exactly as the GitLab `needs: []` declares, and the workflow's concurrency declaration mirrors the other workflows'

#### Scenario: The staging push uses the per-job platform token
- **WHEN** the docker-build job's environment is inspected
- **THEN** the registry variables are mapped to the platform registry — the registry address, the literal lowercase image path of this repository, the actor as the user, and the per-job workflow token as the password — and no repository secret is referenced anywhere

#### Scenario: A fork's pull request fails the push closed
- **WHEN** a fork's pull request runs the docker-build job
- **THEN** the read-only token makes the registry authentication fail, the job fails closed, and no digest artifact is published as evidence of success

#### Scenario: The digest evidence is published even on failure
- **WHEN** the docker-build job fails after the registry retained a digest
- **THEN** `reports/image-digest.txt` and `reports/image.env` are still published as named artifacts, and a consumer loads their single-line `KEY=VALUE` data through the committed loader without sourcing it

## MODIFIED Requirements

### Requirement: The workflow token is least-privilege and fork-safe
Every GitHub workflow SHALL grant its run token least privilege:
workflow-level `contents: read` and no other scope at workflow level. The
single exception is the job that pushes the image to the platform registry:
it MAY grant itself `packages: write` at job level only, and no other job
SHALL declare any permission of its own. Workflows SHALL trigger only on
push and pull_request events, SHALL NOT use `pull_request_target`, and
SHALL reference no repository secret — the registry password is the per-job
platform token, not a stored secret — so a fork's pull request runs
unprivileged: its read-only token fails the registry-pushing job closed.

#### Scenario: Read-only token everywhere
- **WHEN** the workflow files are parsed
- **THEN** workflow-level permissions are exactly `contents: read`, every job except the image-push job declares no permission of its own, and the image-push job declares exactly `contents: read` plus `packages: write` at job level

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
the build workflow, the package template for the package workflow),
single-command gate steps, env-image parity with the pinned file,
least-privilege permissions including the one job-scoped registry write,
the declared baseline variable on the diff-scoped preparation, the prefetch
needs of the database consumers, the concurrency declaration, and the
digest evidence published even on failure.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a job that inlines a tool flag, a bare-tag container reference, a write permission outside the one registry-push job, a preparation missing its declared baseline variable, a database consumer missing its prefetch need, a digest artifact missing its always-publish step)
- **THEN** the suite fails naming the defect
