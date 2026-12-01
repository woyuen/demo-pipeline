# Spec Delta

## REMOVED Requirements

### Requirement: Deferred stages are inert
**Reason**: DAST is permanently out of scope and was the only deferred stage
left; no deferred stage remains, so the requirement has no object.
**Migration**: None. The `dast` job declaration (`ci/templates/deferred.yml`)
and its include are deleted; nothing else references deferred stages.

## MODIFIED Requirements

### Requirement: Ordered pipeline stages
The pipeline SHALL declare four ordered stages — a checks stage (lint,
secrets, IaC scan, the Trivy and Grype vulnerability-database prefetches), a
build-and-test stage (build, test, the gate-logic test job, SAST, SCA), an
image stage (image build), and a security stage (container scan,
supply-chain) — and each job SHALL belong to exactly one of them. A gate's
contract-preparation job SHALL sit in the same stage as the gate it prepares.
A job in a later stage SHALL NOT start until every earlier-stage job it
depends on has succeeded.

#### Scenario: Stage order is enforced
- **WHEN** a job in an earlier stage fails
- **THEN** jobs in later stages do not run and the pipeline fails

#### Scenario: Every job has a stage
- **WHEN** `.gitlab-ci.yml` is parsed
- **THEN** every declared job names one of the four stages and no job is left in a default stage

#### Scenario: The Grype prefetch precedes the supply-chain job
- **WHEN** the pipeline graph is inspected
- **THEN** the `grype-db` prefetch job sits in an earlier stage than the supply-chain job and the supply-chain job depends on it

### Requirement: Implemented gate jobs
The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint,
the secret scan, build, tests, the gate-logic test job, static analysis,
dependency scan, configuration scan, image build with staging push, image
scan, image promotion, the supply-chain step, and the Trivy and Grype
vulnerability-database prefetches (see the per-gate requirements for their
commands and images). Every tool-executing gate SHALL be preceded by a
contract-preparation job whose failure fails the pipeline and prevents the
tool job from running. Only diff-scoped gates receive `BASELINE_COMMIT`. A
real job SHALL fail the pipeline when its check fails.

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
- **WHEN** the Trivy or Grype database prefetch is inspected
- **THEN** it only makes the database available and applies no severity threshold of its own

#### Scenario: Preparation failure blocks the gate
- **WHEN** a gate's contract-preparation job fails
- **THEN** the gate's tool job does not run and the pipeline fails

### Requirement: Pinned scanner tooling
The secret scanner and the static analysis scanner used by the hooks SHALL run
as local binaries pinned through mise (`mise.toml`) with a version and, where
the installation backend supports it, a digest. The same scanners run in CI as
digest-pinned container images declared in the single repository file
`ci/tool-images.env`. Every CI tool image SHALL be pinned there as tag plus
sha256 digest. The SBOM, VEX and signing tools are not images: their release
versions SHALL be pinned in the single repository file `ci/tool-versions.list`
and installed at job start from checksum-verified releases onto the pinned
base image. The Python gate jobs SHALL run in a digest-pinned Python image
(`PYTHON_IMAGE`) declared in the same file; the local interpreter is pinned
through mise and the project virtualenv holds only the pinned dev tooling. No
image digest literal may appear in a script, hook definition or package
script; the Semgrep rules digest lives only in the Semgrep rules
configuration.

#### Scenario: Single source of image identity
- **WHEN** CI runs a scanner
- **THEN** the image reference is read from the pinned image file and no `@sha256:` literal appears in the scripts, the hook definitions or `package.json`

#### Scenario: Scanners write no source files
- **WHEN** a scanner runs during a hook
- **THEN** it writes only to `reports/` and `.semgrep-cache/`, and tracked files are unchanged in `git status --short`

#### Scenario: Secret scanner makes no outbound call
- **WHEN** the secret scanner runs during a hook
- **THEN** it performs no outbound network call (live validation disabled) and completes using only the pinned binary

#### Scenario: Analysis scanner uses the pinned rules
- **WHEN** the static analysis scanner runs during a hook
- **THEN** it scans with the rule groups declared in the Semgrep rules configuration, downloaded from the official semgrep-rules repository at the recorded digest (cache at most 3 days old, shared between developer and CI), and sends no source code off the machine

#### Scenario: SBOM and signing tools are pinned
- **WHEN** the pinned version file is inspected
- **THEN** it contains `SYFT_VERSION`, `GRYPE_VERSION` and `COSIGN_VERSION`, and the supply-chain jobs install the tools at job start from those releases, verified against each release's published checksums file, on the pinned base image

#### Scenario: Python image is pinned
- **WHEN** the pinned image file is inspected
- **THEN** it contains a `PYTHON_IMAGE` entry with tag plus sha256 digest, and the preparation and audit jobs run in that image

### Requirement: Commit hook gate
The git commit hook (lefthook) SHALL run in parallel `pnpm lint`,
`pnpm typecheck`, the secret scan over the exact staged content, and the
static application security analysis over the staged files, both invoked
through the committed local gate entry that chains the same steps the
pipeline runs, without job boundaries. The commit MUST abort when any check
fails.

#### Scenario: Clean staged change commits
- **WHEN** a developer commits a staged change with no lint, type, secret, or analysis finding
- **THEN** every pre-commit check exits 0 and the commit is created

#### Scenario: Lint failure blocks commit
- **WHEN** a staged file has a lint violation
- **THEN** the commit aborts and the lint output names the file

#### Scenario: Staged fake secret blocks commit
- **WHEN** a staged file contains a string matching a pinned secret rule
- **THEN** the commit aborts and the secret report names the file and rule

#### Scenario: Security finding blocks commit
- **WHEN** a staged source file contains a static-analysis finding
- **THEN** the commit aborts and the SARIF report contains the finding

### Requirement: Push hook gate
The git push hook (lefthook) SHALL run in parallel `pnpm lint`,
`pnpm typecheck`, `pnpm test`, the secret scan limited to the changes made
since the baseline commit, and the static application security analysis
likewise, both invoked through the committed local gate entry. The baseline is
resolved by `ci/baseline-commit.sh` (the merge-base of the trunk and HEAD;
CI platforms inject theirs, e.g. `CI_MERGE_REQUEST_DIFF_BASE_SHA`). When no
baseline resolves, the secret scan covers the full git history and the static
analysis the whole tree. Any reported finding MUST block the push; findings
on code untouched since the baseline are not reported at all, so
pre-existing findings on old code pass.

#### Scenario: Green push proceeds
- **WHEN** a developer pushes with every pre-push check passing
- **THEN** all checks exit 0 and the push proceeds

#### Scenario: Failing test blocks push
- **WHEN** a test fails at push time
- **THEN** the push aborts and the test output is shown

#### Scenario: Findings on untouched code do not block push
- **WHEN** the pushed changes touch only files without new secret or analysis findings, while older untouched code contains findings
- **THEN** the reports contain no finding from the untouched code and the push proceeds

#### Scenario: No baseline resolves and the gates scan everything
- **WHEN** the baseline cannot be resolved (no trunk ref, shallow checkout)
- **THEN** the secret scan covers the full git history, the static analysis covers the whole tree, and any finding still blocks the push

### Requirement: Images referenced through variables
Every `image:` the pipeline pulls SHALL come from a variable defined once in
the root `variables:` block, whose value is the digest-pinned reference in
`ci/tool-images.env` (`NODE_IMAGE`, `SEMGREP_IMAGE`, `KINGFISHER_IMAGE`,
`PYTHON_IMAGE`). Defining the reference once avoids repeating the digest
across job modules.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

### Requirement: Node jobs share a frozen-install template
Every Node.js job SHALL pull its environment from a single hidden template
(`.node`) with `extends:`, which installs the pinned pnpm, keeps the pnpm
store inside the project, and runs a frozen install against the committed
lockfile, with a cache keyed on that lockfile. Scanner jobs, shell-only
guards, and Python gate jobs SHALL NOT extend the template, so they never
install Node dependencies.

#### Scenario: Node job installs before running
- **WHEN** a Node job (lint, build, test) runs on a clean runner
- **THEN** it installs the pinned pnpm and installs dependencies from the lockfile before its command runs

#### Scenario: Scanner and guard jobs skip the install
- **WHEN** the secret, analysis, image-guard, or Python gate jobs run
- **THEN** they do not extend `.node` and start no Node dependency install
