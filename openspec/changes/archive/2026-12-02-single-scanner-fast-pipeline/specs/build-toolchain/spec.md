# Spec Delta

## RENAMED Requirements

- FROM: `Ordered pipeline stages`
- TO: `Dependency-driven pipeline scheduling`

- FROM: `Trivy reports are published by the pipeline`
- TO: `Gate reports are published by the pipeline`

## MODIFIED Requirements

### Requirement: Ordered pipeline stages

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
- **THEN** the jobs that need it do not run and the pipeline fails, and every job still running is canceled as soon as the failure happens

#### Scenario: Every job has a stage
- **WHEN** the pipeline files are parsed
- **THEN** every declared job names one of the declared stages and no job is left in a default stage

#### Scenario: The Grype prefetch precedes the supply-chain job
- **WHEN** the pipeline graph is inspected
- **THEN** the `grype-db` prefetch job is a declared need of the dependency-scan preparation and of the supply-chain matcher preparation

### Requirement: Implemented gate jobs

The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint,
the secret scan, build, tests, the gate-logic test job, static analysis,
dependency scan, configuration scan, image build with staging push, the
supply-chain step (catalogue, matcher with the image verdict, signing), image
promotion, and the Grype vulnerability-database prefetch (see the per-gate
requirements for their commands and images). Every tool-executing gate SHALL be
preceded by a contract-preparation job whose failure fails the pipeline and
prevents the tool job from running. Only the diff-scoped gates' preparation
jobs receive `BASELINE_COMMIT`, declared by the provider adapter; their tool
jobs receive the computed scan arguments through their contracts. A real job
SHALL fail the pipeline when its check fails.

#### Scenario: Clean pipeline passes
- **WHEN** every real job runs on a change with no lint, test, secret, analysis, dependency, or configuration finding
- **THEN** each job exits 0 and the pipeline succeeds

#### Scenario: Lint failure blocks
- **WHEN** `pnpm lint` fails
- **THEN** the lint job fails and the pipeline fails

#### Scenario: Test failure blocks
- **WHEN** `pnpm test` fails
- **THEN** the test job fails and the pipeline fails

#### Scenario: Gate-logic test failure blocks
- **WHEN** the gate-logic test job fails
- **THEN** the pipeline fails

#### Scenario: Secret finding blocks
- **WHEN** the secret scan reports a finding on a change since the baseline
- **THEN** the secrets job exits non-zero and the pipeline fails

#### Scenario: Analysis finding blocks
- **WHEN** the static analysis reports a finding on code changed since the baseline
- **THEN** the SAST job exits non-zero and the pipeline fails

#### Scenario: Dependency finding blocks
- **WHEN** the SCA gate reports a CRITICAL or HIGH dependency vulnerability that no VEX statement justifies
- **THEN** the SCA job exits non-zero and the pipeline fails

#### Scenario: Configuration finding blocks
- **WHEN** the IaC gate reports a CRITICAL or HIGH configuration finding
- **THEN** the IaC job exits non-zero and the pipeline fails

#### Scenario: Image build failure blocks
- **WHEN** the image cannot be built or the staging push fails
- **THEN** the `docker-build` job exits non-zero and the pipeline fails

#### Scenario: Image scan finding blocks
- **WHEN** the supply-chain matcher pass reports a CRITICAL or HIGH image vulnerability that no VEX statement justifies
- **THEN** the supply-chain vex job exits non-zero and the pipeline fails

#### Scenario: Supply-chain failure blocks
- **WHEN** the Grype database prefetch or the supply-chain step fails
- **THEN** the pipeline fails and the `docker-promote` job does not run

#### Scenario: Promotion failure blocks
- **WHEN** the registry rejects the promotion pull or push, or the promoted digest differs from the recorded staged digest
- **THEN** the `docker-promote` job exits non-zero and the pipeline fails

#### Scenario: Database prefetch applies no gate
- **WHEN** the Grype database prefetch is inspected
- **THEN** it only makes the database available and applies no severity threshold of its own

#### Scenario: Preparation failure blocks the gate
- **WHEN** a gate's contract-preparation job fails
- **THEN** the gate's tool job does not run and the pipeline fails

### Requirement: Dependency scan blocking policy

The pipeline SHALL scan the dependency graph declared by the committed lockfile
and manifest with the pinned dependency scanner and SHALL write
`reports/grype-sca.sarif` (the published report) and `reports/grype-sca.json`
(the full-severity record) in every mode. A CRITICAL or HIGH vulnerability that
no VEX statement justifies SHALL block the pipeline; MEDIUM and LOW
vulnerabilities SHALL be reported without blocking. A scan that could not run
to completion SHALL block in every mode, and a blocking run that leaves no
report SHALL also block.

#### Scenario: Clean dependency graph passes
- **WHEN** the dependency scan finds no CRITICAL or HIGH vulnerability
- **THEN** it exits 0 and `reports/grype-sca.sarif` exists with no blocking finding

#### Scenario: High severity blocks
- **WHEN** the lockfile resolves a dependency with a HIGH vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and `reports/grype-sca.sarif` names that vulnerability

#### Scenario: Critical severity blocks
- **WHEN** the lockfile resolves a dependency with a CRITICAL vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and `reports/grype-sca.sarif` names that vulnerability

#### Scenario: Medium and low report without blocking
- **WHEN** the dependency scan finds only MEDIUM and LOW vulnerabilities
- **THEN** the gate exits 0 and those findings remain in `reports/grype-sca.sarif`

#### Scenario: VEX-justified finding does not block
- **WHEN** a CRITICAL or HIGH finding is covered by a VEX statement that marks it not affected
- **THEN** the gate exits 0 and the finding is no longer reported as a blocking result

#### Scenario: Scan error blocks
- **WHEN** the dependency scan cannot complete (its vulnerability database is missing or unreadable, or the scanner returns an error)
- **THEN** the gate exits non-zero in every mode instead of reporting a clean verdict

#### Scenario: Missing report blocks a blocking run
- **WHEN** the dependency scan exits with a blocking outcome but `reports/grype-sca.sarif` was not written
- **THEN** the gate exits non-zero with a message naming the missing report

### Requirement: Ignore list comes from one committed file

The configuration scan SHALL read its exclusion list from the single committed
ignore file at the repository root (the `trivyignore` file, one entry per line,
`#` comments and blank lines allowed) and SHALL pass it explicitly to each of
the gate's invocations; a missing or unreadable ignore file SHALL fail the gate
instead of scanning unfiltered. The gate SHALL carry no ignore pattern of its
own. The dependency scan carries no exclusion list of its own: its
vulnerability exclusions are the committed VEX statements the scanner applies.

#### Scenario: Ignored finding does not block
- **WHEN** a CRITICAL or HIGH configuration finding matches an entry in the ignore file
- **THEN** the gate exits 0 and the ignored finding is not reported as a blocking result

#### Scenario: Ignore file is passed to every scan
- **WHEN** the configuration scan invokes the scanner, in the verdict pass or the report pass
- **THEN** the scan is given the committed ignore file at the repository root

#### Scenario: Missing ignore file fails closed
- **WHEN** the ignore file does not exist or is unreadable
- **THEN** the gate exits non-zero with a message naming the missing ignore file instead of scanning unfiltered

#### Scenario: An entry outside the ignore list still blocks
- **WHEN** the ignore file exists and a CRITICAL finding matches no entry in it
- **THEN** the gate exits non-zero

### Requirement: Vulnerability database is prefetched once and cached for 18 hours

The pipeline SHALL run one database prefetch job ahead of the vulnerability
gates that downloads the Grype vulnerability database and caches the result for
at most 18 hours, so the database is downloaded only when the cache entry is
older than that window or missing. Both Grype gates — the dependency scan and
the supply-chain matcher — SHALL consume the prefetched cache and SHALL NOT
download a database themselves. The configuration scan is unaffected and does
not consume the vulnerability database.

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

#### Scenario: Failed prefetch fails closed
- **WHEN** the prefetch job cannot produce a usable database, or a consuming gate is handed a cache location that holds none
- **THEN** the pipeline fails and the consuming gate reports the missing database instead of passing as clean

### Requirement: Trivy reports are published by the pipeline

The SCA and IaC jobs SHALL publish their reports as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing dependency gate keeps its report
- **WHEN** the SCA job fails on a blocking finding
- **THEN** `reports/grype-sca.sarif` and `reports/grype-sca.json` are available as pipeline artifacts

#### Scenario: Failing configuration gate keeps its report
- **WHEN** the IaC job fails on a blocking finding
- **THEN** `reports/trivy-iac.sarif` and `reports/trivy-iac.json` are available as pipeline artifacts

### Requirement: Promotion is the only path to the published reference

The workflow SHALL be: build and stage the image, publish the digest as an
artifact, catalogue the staged image by digest and match the catalogue with
the image blocking verdict, produce and sign the SBOM and VEX evidence for that
same digest, and promote it to `<registry image path>:<commit SHA>` only when
the supply-chain step passed. The promotion SHALL pull the staged image by
digest, publish the same manifest under the commit tag, and SHALL fail closed,
naming both digests, when the digest the registry retains for the promoted tag
differs from the staged digest.

#### Scenario: Clean scan allows the promotion
- **WHEN** the supply-chain matcher finds nothing at or above the blocking severity for the staged digest and the supply-chain step succeeded
- **THEN** the promotion job runs, the registry serves `<registry image path>:<commit SHA>`, and the digest it retains for that tag is the staged digest

#### Scenario: Blocking finding stops the promotion
- **WHEN** the matcher pass reports a CRITICAL or HIGH vulnerability that no VEX statement justifies, or the pass could not run to completion
- **THEN** the supply-chain step fails, the promotion job does not run, the registry holds no `<commit SHA>` tag for that build, and the pipeline fails with the matcher's reports published

#### Scenario: Missing supply-chain evidence stops the promotion
- **WHEN** the supply-chain step fails or did not run for the staged digest
- **THEN** the promotion job does not run and the registry holds no `<commit SHA>` tag for that build

#### Scenario: Promoted digest equals scanned digest
- **WHEN** the promotion job pushes the commit tag
- **THEN** it re-reads the digest the registry retains for the promoted tag, and when it differs from the staged digest recorded by the build it exits non-zero naming both digests and no pushed-digest artifact is published as evidence of success

#### Scenario: The promoted image is the scanned image
- **WHEN** the promotion job fetches the image
- **THEN** it pulls the staged image by digest, so a staging tag moved by a concurrent pipeline cannot change which manifest is promoted

#### Scenario: Nothing is published from a failed build
- **WHEN** the build or staging push fails
- **THEN** no digest artifact is published as evidence of success, the supply-chain and promotion jobs do not run, and the registry holds no `<commit SHA>` tag for that build

## ADDED Requirements

### Requirement: Gate reports are written

The secret scan SHALL write `reports/kingfisher.sarif`, the static analysis
`reports/semgrep.sarif`, the dependency scan `reports/grype-sca.sarif` and the
configuration scan `reports/trivy-iac.sarif`, each in every mode. Each gate
blocks only under its own policy — block-by-default for the secret and
analysis scans, the severity threshold for the dependency and configuration
scans. A scan error MUST block in every mode. All reports MUST be ignored by
version control.

#### Scenario: Secret report written
- **WHEN** the secret scan runs on a clean tree
- **THEN** it exits 0 and `reports/kingfisher.sarif` exists with no findings

#### Scenario: Analysis finding blocks
- **WHEN** a source file contains a static-analysis finding from the rule set
- **THEN** the analysis exits non-zero and the finding is present in `reports/semgrep.sarif`

#### Scenario: Observe-only mode reports without blocking
- **WHEN** `SAST_BLOCKING=false` or `SECRETS_BLOCKING=false` is set and findings exist
- **THEN** the gate exits 0 and the findings remain in the SARIF report

#### Scenario: Dependency findings block at or above the threshold
- **WHEN** the dependency scan reports a CRITICAL or HIGH vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and the finding is present in `reports/grype-sca.sarif`

#### Scenario: Configuration findings block at or above the threshold
- **WHEN** the configuration scan reports a CRITICAL or HIGH finding no ignore-file entry covers
- **THEN** the gate exits non-zero and the finding is present in `reports/trivy-iac.sarif`

#### Scenario: Below-threshold findings report without blocking
- **WHEN** the dependency or configuration scan reports only MEDIUM and LOW findings
- **THEN** the corresponding gate exits 0 and the findings remain in its report

#### Scenario: Reports are not committed
- **WHEN** the repository ignores are inspected
- **THEN** `reports/`, `dist/`, coverage and scanner caches are ignored

## REMOVED Requirements

### Requirement: Scanner reports

**Reason**: Every report path and both threshold scenarios in the requirement
are bound to the removed Trivy dependency scan; with Grype as the dependency
scanner the requirement is superseded, not modified (the configuration scan
keeps Trivy and its report path unchanged).

**Migration**: Superseded by "Gate reports are written" — the same guarantees
over the current report paths (`kingfisher.sarif`, `semgrep.sarif`,
`grype-sca.sarif`, `trivy-iac.sarif`).

### Requirement: Container scan consumes the prefetched database and the registry image

**Reason**: The container-scan gate is removed together with its scanner (the
single-scanner decision of 2026-12-02). The image verdict moves into the
supply-chain matcher pass, which consumes the SBOM catalogue of the staged
digest — never the registry — and the prefetched Grype database.

**Migration**: The staged digest remains the only scan target: the catalogue
names it and the promotion verifies it. `reports/trivy-image.sarif` stops being
produced; the promotion audit and the sign preparation stop requiring it. The
registry-authenticated scan pass disappears with the gate; the catalogue pass
keeps authenticating through its own documented environment variables.
