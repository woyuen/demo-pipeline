# Spec Delta

## MODIFIED Requirements

### Requirement: Implemented gate jobs
The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint, the
secret scan, build, tests, static analysis, dependency scan, configuration scan,
and the vulnerability-database prefetch preceding the dependency scan (see the
per-gate requirements for their commands and images). Only diff-scoped gates
receive `BASELINE_COMMIT`. A real job SHALL fail the pipeline when its check
fails.

#### Scenario: Clean pipeline passes
- **WHEN** every real job runs on a change with no lint, test, secret, analysis, dependency, or configuration finding
- **THEN** each job exits 0 and the pipeline succeeds

#### Scenario: Lint failure blocks
- **WHEN** `pnpm lint` fails
- **THEN** the lint job fails and the pipeline fails

#### Scenario: Test failure blocks
- **WHEN** `pnpm test` fails
- **THEN** the test job fails and the pipeline fails

#### Scenario: Secret finding blocks
- **WHEN** `ci/secrets.sh` reports a finding on a change since the baseline
- **THEN** the secrets job exits non-zero and the pipeline fails

#### Scenario: Analysis finding blocks
- **WHEN** `ci/sast.sh` reports a finding on code changed since the baseline
- **THEN** the SAST job exits non-zero and the pipeline fails

#### Scenario: Dependency finding blocks
- **WHEN** the SCA gate reports a CRITICAL or HIGH dependency vulnerability that no VEX statement justifies
- **THEN** the SCA job exits non-zero and the pipeline fails

#### Scenario: Configuration finding blocks
- **WHEN** the IaC gate reports a CRITICAL or HIGH configuration finding
- **THEN** the IaC job exits non-zero and the pipeline fails

#### Scenario: Database prefetch applies no gate
- **WHEN** the vulnerability-database prefetch is inspected
- **THEN** it only makes the database available and applies no severity threshold of its own

### Requirement: Scanner reports
The secret scan SHALL write `reports/kingfisher.sarif`, the static analysis
`reports/semgrep.sarif`, the dependency scan `reports/trivy-sca.sarif` and the
configuration scan `reports/trivy-iac.sarif`, each in every mode. Semgrep and
the secret scan keep their own block-by-default policy; Trivy reports block
only under the threshold policy defined by their own requirements. A scan error
MUST block in every mode. All reports MUST be ignored by version control.

#### Scenario: Secret report written
- **WHEN** the secret scan runs on a clean tree
- **THEN** it exits 0 and `reports/kingfisher.sarif` exists with no findings

#### Scenario: Analysis finding blocks
- **WHEN** a source file contains a static-analysis finding from the rule set
- **THEN** the analysis exits non-zero and the finding is present in `reports/semgrep.sarif`

#### Scenario: Observe-only mode reports without blocking
- **WHEN** `SAST_BLOCKING=false` or `SECRETS_BLOCKING=false` is set and findings exist
- **THEN** the gate exits 0 and the findings remain in the SARIF report

#### Scenario: Trivy findings block at or above the threshold
- **WHEN** the dependency or configuration scan reports a CRITICAL or HIGH finding that no VEX statement justifies
- **THEN** the corresponding gate exits non-zero and the finding is present in its SARIF report

#### Scenario: Trivy findings below the threshold report without blocking
- **WHEN** the dependency or configuration scan reports only MEDIUM and LOW findings
- **THEN** the corresponding gate exits 0 and the findings remain in its SARIF report

#### Scenario: Reports are not committed
- **WHEN** the repository ignores are inspected
- **THEN** `reports/`, `dist/`, coverage and scanner caches are ignored

### Requirement: Deferred stages are inert
Stages whose tooling is not yet implemented SHALL be declared in their final
position but SHALL NOT be scheduled, so they never run and never fail a
pipeline. Each SHALL name the artifact it will later produce, and no image
reference for these tools SHALL be added to the pinned image file in this
change.

#### Scenario: Deferred jobs do not run
- **WHEN** any pipeline runs
- **THEN** no deferred job is scheduled and the pipeline outcome is unaffected by them

#### Scenario: Deferred jobs name their future artifact
- **WHEN** the deferred jobs are inspected
- **THEN** each names the artifact it will produce (for example the SPDX and CycloneDX SBOM and the OpenVEX and CycloneDX VEX for the supply-chain job, the image vulnerability SARIF and the ZAP report for the container scan and DAST)

#### Scenario: Deferred tools stay out of the pinned image file
- **WHEN** the deferred stages are inspected
- **THEN** the image build, container scan, DAST, and supply-chain jobs are declared and none of their tool images appears in `ci/tool-images.env`

#### Scenario: Digest guard stays green
- **WHEN** the digest guard runs after this change
- **THEN** it exits 0 because no deferred tool image was added to the pinned image file

## ADDED Requirements

### Requirement: Dependency scan blocking policy
The pipeline SHALL scan the dependency graph declared by the committed lockfile
and manifest with the pinned dependency scanner and SHALL write
`reports/trivy-sca.sarif` in every mode. A CRITICAL or HIGH vulnerability that
no VEX statement justifies SHALL block the pipeline; MEDIUM and LOW
vulnerabilities SHALL be reported in the SARIF report without blocking. A scan
that could not run to completion SHALL block in every mode, and a blocking run
that leaves no report SHALL also block.

#### Scenario: Clean dependency graph passes
- **WHEN** the dependency scan finds no CRITICAL or HIGH vulnerability
- **THEN** it exits 0 and `reports/trivy-sca.sarif` exists with no blocking finding

#### Scenario: High severity blocks
- **WHEN** the lockfile resolves a dependency with a HIGH vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and `reports/trivy-sca.sarif` names that vulnerability

#### Scenario: Critical severity blocks
- **WHEN** the lockfile resolves a dependency with a CRITICAL vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and `reports/trivy-sca.sarif` names that vulnerability

#### Scenario: Medium and low report without blocking
- **WHEN** the dependency scan finds only MEDIUM and LOW vulnerabilities
- **THEN** the gate exits 0 and those findings remain in `reports/trivy-sca.sarif`

#### Scenario: VEX-justified finding does not block
- **WHEN** a CRITICAL or HIGH finding is covered by a VEX statement that marks it not affected
- **THEN** the gate exits 0 and the finding is no longer reported as a blocking result

#### Scenario: Scan error blocks
- **WHEN** the dependency scan cannot complete (its vulnerability database is missing or unreadable, or the scanner returns an error)
- **THEN** the gate exits non-zero in every mode instead of reporting a clean verdict

#### Scenario: Missing report blocks a blocking run
- **WHEN** the dependency scan exits with a blocking outcome but `reports/trivy-sca.sarif` was not written
- **THEN** the gate exits non-zero with a message naming the missing report

### Requirement: Configuration scan blocking policy
The pipeline SHALL scan the repository configuration shipped with the build —
at least the container build definition, the pipeline definitions, and the SQL
migration files — with the pinned mapping scanner and SHALL write
`reports/trivy-iac.sarif` in every mode. CRITICAL and HIGH findings SHALL block
the pipeline; MEDIUM and LOW findings SHALL be reported without blocking. A scan
error SHALL block in every mode.

#### Scenario: Clean configuration passes
- **WHEN** the configuration scan finds no CRITICAL or HIGH finding
- **THEN** it exits 0 and `reports/trivy-iac.sarif` exists

#### Scenario: High severity finding blocks
- **WHEN** the build definition contains a HIGH configuration finding
- **THEN** the IaC gate exits non-zero and `reports/trivy-iac.sarif` names the offending file and check

#### Scenario: Critical severity finding blocks
- **WHEN** the build definition contains a CRITICAL configuration finding
- **THEN** the IaC gate exits non-zero and `reports/trivy-iac.sarif` names the offending file and check

#### Scenario: Medium and low findings report without blocking
- **WHEN** the configuration scan finds only MEDIUM and LOW findings
- **THEN** the gate exits 0 and those findings remain in `reports/trivy-iac.sarif`

#### Scenario: Scan error blocks
- **WHEN** the configuration scan cannot complete
- **THEN** the gate exits non-zero instead of reporting a clean verdict

### Requirement: Ignore list comes from one committed file
Both Trivy gates SHALL read their exclusion list from a single committed ignore
file at the repository root (the `trivyignore` file, one entry per line, `#`
comments and blank lines allowed) and SHALL pass it explicitly to every scan; a
missing or unreadable ignore file SHALL fail the gate instead of scanning
unfiltered. The gates SHALL carry no ignore pattern of their own.

#### Scenario: Ignored finding does not block
- **WHEN** a CRITICAL or HIGH finding matches an entry in the ignore file
- **THEN** the gate exits 0 and the ignored finding is not reported as a blocking result

#### Scenario: Ignore file is passed to every scan
- **WHEN** either gate invokes the scanner, in the verdict pass or the report pass
- **THEN** the scan is given the committed ignore file at the repository root

#### Scenario: Missing ignore file fails closed
- **WHEN** the ignore file does not exist or is unreadable
- **THEN** the gate exits non-zero with a message naming the missing ignore file instead of scanning unfiltered

#### Scenario: An entry outside the ignore list still blocks
- **WHEN** the ignore file exists and a CRITICAL finding matches no entry in it
- **THEN** the gate exits non-zero

### Requirement: Vulnerability database is prefetched once and cached for 18 hours
The pipeline SHALL run a database prefetch job ahead of the dependency scan that
downloads the vulnerability database and caches the result for at most 18
hours, so the database is downloaded only when the cache entry is older than
that window or missing. The dependency scan SHALL consume the prefetched cache
and SHALL NOT download a database itself. The configuration scan is unaffected
and does not consume the vulnerability database.

#### Scenario: Fresh cache skips the download
- **WHEN** the prefetch job runs and a cache entry younger than 18 hours exists
- **THEN** it reuses the cached database and performs no download

#### Scenario: Stale or missing cache downloads
- **WHEN** the prefetch job runs with no cache entry, or an entry older than 18 hours
- **THEN** it downloads the database and refreshes the cache

#### Scenario: SCA consumes the prefetched cache
- **WHEN** the dependency scan runs after the prefetch job
- **THEN** it reads the database from the prefetched cache location and downloads nothing

#### Scenario: Failed prefetch fails closed
- **WHEN** the prefetch job cannot produce a usable database, or the dependency scan is handed a cache location that holds none
- **THEN** the pipeline fails and the dependency scan reports the missing database instead of passing as clean

### Requirement: Trivy reports are published by the pipeline
The SCA and IaC jobs SHALL publish their SARIF reports as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing dependency gate keeps its report
- **WHEN** the SCA job fails on a blocking finding
- **THEN** `reports/trivy-sca.sarif` is available as a pipeline artifact

#### Scenario: Failing configuration gate keeps its report
- **WHEN** the IaC job fails on a blocking finding
- **THEN** `reports/trivy-iac.sarif` is available as a pipeline artifact
