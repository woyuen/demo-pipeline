# Spec Delta

## MODIFIED Requirements

### Requirement: Implemented gate jobs
The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint,
the secret scan, build, tests, the gate-logic test job, static analysis,
dependency scan, configuration scan, image build with staging push, image
scan, image promotion, the supply-chain step, and the Trivy and Grype
vulnerability-database prefetches (see the per-gate requirements for their
commands and images). Every tool-executing gate SHALL be preceded by a
contract-preparation job whose failure fails the pipeline and prevents the
tool job from running. Only the diff-scoped gates' preparation jobs receive
`BASELINE_COMMIT`, declared by the provider adapter; their tool jobs receive
the computed scan arguments through their contracts. A real job SHALL fail
the pipeline when its check fails.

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
- **WHEN** the image scan reports a CRITICAL or HIGH vulnerability that no VEX statement justifies
- **THEN** the `container-scan` job exits non-zero and the pipeline fails

#### Scenario: Supply-chain failure blocks
- **WHEN** the `grype-db` prefetch or the supply-chain step fails
- **THEN** the pipeline fails and the `docker-promote` job does not run

#### Scenario: Promotion failure blocks
- **WHEN** the registry rejects the promotion pull or push, or the promoted digest differs from the scanned digest
- **THEN** the `docker-promote` job exits non-zero and the pipeline fails

#### Scenario: Database prefetch applies no gate
- **WHEN** the Trivy or Grype vulnerability database prefetch is inspected
- **THEN** it only makes the database available and applies no severity threshold of its own

#### Scenario: Preparation failure blocks the gate
- **WHEN** a gate's contract-preparation job fails
- **THEN** the gate's tool job does not run and the pipeline fails

### Requirement: Missing ignore file fails closed
The secrets preparation SHALL fail closed, naming the committed ignore file,
when it is absent, unreadable, or lists no path, instead of scanning the
checkout unfiltered; the gate's tool is never invoked.

#### Scenario: Absent ignore file blocks the gate
- **WHEN** the preparation runs and the ignore file does not exist
- **THEN** it exits non-zero naming the missing file, writes no contract, and the gate's tool is never invoked

#### Scenario: Empty ignore file blocks the gate
- **WHEN** the ignore file contains only comments and blank lines
- **THEN** the preparation exits non-zero naming the file and writes no contract

### Requirement: Hook gate fails closed
Each hook command SHALL propagate every component's exit status and MUST print
one result line per check. A missing pinned binary, a missing or malformed
pinned reference (the scanner image file used by CI, or the Semgrep rules
configuration), or an unavailable rules source SHALL fail the hook with a
message naming the prerequisite; the gate MUST NOT skip a check and continue.

#### Scenario: Missing pinned binary blocks
- **WHEN** a required scanner binary is absent from the mise pins or not installed
- **THEN** the hook exits non-zero and names the missing tool

#### Scenario: Malformed pinned reference blocks
- **WHEN** `ci/tool-images.env` contains a reference without `@sha256:` (validated by the digest guard, `PYTHONPATH=ci python3 -m gates.check_digests`), or the Semgrep rules configuration carries a malformed digest
- **THEN** the gate exits non-zero and names the offending entry

#### Scenario: Unresolvable rules source blocks
- **WHEN** the Semgrep rules cache is empty and the pinned rules source is unreachable
- **THEN** the analysis gate exits non-zero with a message naming the prerequisite

#### Scenario: Per-check summary is printed
- **WHEN** the pre-push hook finishes
- **THEN** one line per check is printed with its pass/fail result and the exit status is non-zero if any failed

## REMOVED Requirements

### Requirement: Diff-scoped baseline in the pipeline
**Reason**: The CI-side baseline resolution changes mechanism: the provider
adapter now injects the platform's merge-request diff base as a declared
`variables:` entry on the gates' preparation jobs, and pipelines without a
diff base scan everything. The old requirement names `ci/baseline-commit.sh`
as the pipeline's resolver and carries a "Trunk checkout uses the merge base"
scenario that no longer describes any CI behavior — the trunk merge-base
resolved to `HEAD` itself, an empty diff scanned as a pass; that script
remains the local (hooks) resolver only, which the "Push hook gate"
requirement already covers.
**Migration**: Replaced by "Diff-scoped baseline from the platform diff
base", which keeps the merge-request and all-zero scenarios and states the
no-diff-base fallback.

## ADDED Requirements

### Requirement: Diff-scoped baseline from the platform diff base
The secret scan and the static analysis SHALL be limited to changes since
the merge request diff base when the platform provides one; the provider
adapter SHALL inject it as `BASELINE_COMMIT` through a declared job
variable on the gates' preparation jobs, and the tool jobs' scripts SHALL
be bare wrapper calls. When no diff base resolves, the scans SHALL cover
the full history (secrets) or the whole tree (analysis). An empty or
all-zero value SHALL be treated as no baseline.

#### Scenario: Merge request uses the diff base
- **WHEN** the pipeline runs for a merge request
- **THEN** `BASELINE_COMMIT` equals the merge request diff base on the preparation jobs and only changes since it are reported

#### Scenario: Pipeline without a diff base scans everything
- **WHEN** the pipeline runs without a merge request diff base
- **THEN** no baseline reaches the preparations and the gates scan the full history or the whole tree, still failing on any finding

#### Scenario: All-zero commit id is never a baseline
- **WHEN** the platform would supply an all-zero commit id
- **THEN** the preparation treats it as no baseline and the gate scans everything rather than using an invalid reference
