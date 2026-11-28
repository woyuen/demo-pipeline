# Spec Delta

## MODIFIED Requirements

### Requirement: Promotion is the only path to the published reference
The workflow SHALL be: build and stage the image, publish the digest as an
artifact, scan the staged image by digest from the registry, produce and sign
the SBOM and VEX evidence for that same digest, and promote it to
`<registry image path>:<commit SHA>` only when the scan and the supply-chain
step both passed. The promotion SHALL pull the staged image by digest, publish
the same manifest under the commit tag, and SHALL fail closed, naming both
digests, when the digest the registry retains for the promoted tag differs
from the scanned digest.

#### Scenario: Clean scan allows the promotion
- **WHEN** the container scan of the staged image finds nothing at or above the blocking severity and the supply-chain step succeeded for the same digest
- **THEN** the promotion job runs, the registry serves `<registry image path>:<commit SHA>`, and the digest it retains for that tag is the scanned digest

#### Scenario: Blocking finding stops the promotion
- **WHEN** the container scan finds a CRITICAL or HIGH vulnerability that no VEX statement justifies, or the scan could not run to completion
- **THEN** the promotion job does not run, the registry holds no `<commit SHA>` tag for that build, and the pipeline fails with the scan report published

#### Scenario: Missing supply-chain evidence stops the promotion
- **WHEN** the supply-chain step fails or did not run for the scanned digest
- **THEN** the promotion job does not run and the registry holds no `<commit SHA>` tag for that build

#### Scenario: Promoted digest equals scanned digest
- **WHEN** the promotion job pushes the commit tag
- **THEN** it re-reads the digest the registry retains for the promoted tag, and when it differs from the scanned digest it exits non-zero naming both digests and no pushed-digest artifact is published as evidence of success

#### Scenario: The promoted image is the scanned image
- **WHEN** the promotion job fetches the image
- **THEN** it pulls the staged image by digest, so a staging tag moved by a concurrent pipeline cannot change which manifest is promoted

#### Scenario: Nothing is published from a failed build
- **WHEN** the build or staging push fails
- **THEN** no digest artifact is published as evidence of success, the scan, supply-chain and promotion jobs do not run, and the registry holds no `<commit SHA>` tag for that build

### Requirement: Pinned scanner tooling
The secret scanner and the static analysis scanner used by the hooks SHALL run
as local binaries pinned through mise (`mise.toml`) with a version and, where
the installation backend supports it, a digest. The same scanners run in CI as
digest-pinned container images declared in the single repository file
`ci/tool-images.env`. Every CI tool image SHALL be pinned there as tag plus
sha256 digest. The SBOM, VEX and signing tools are not images: their release
versions SHALL be pinned in the single repository file `ci/tool-versions.list`
and installed at job start from checksum-verified releases onto the pinned
base image. No image digest literal may appear in a script, hook definition or
package script; the Semgrep rules digest lives only in the Semgrep rules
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

### Requirement: Deferred stages are inert
Stages whose tooling is not yet implemented SHALL be declared in their final
position but SHALL NOT be scheduled, so they never run and never fail a
pipeline. Each SHALL name the artifact it will later produce, and no image
reference for these tools SHALL be added to the pinned image file while they
remain deferred. Only the DAST job remains deferred after this change.

#### Scenario: Deferred jobs do not run
- **WHEN** any pipeline runs
- **THEN** the DAST job is not scheduled and the pipeline outcome is unaffected by it

#### Scenario: Deferred jobs name their future artifact
- **WHEN** the deferred job is inspected
- **THEN** it names the ZAP report it will produce

#### Scenario: Deferred tools stay out of the pinned image file
- **WHEN** the deferred stage is inspected
- **THEN** the DAST job is declared and the ZAP image does not appear in `ci/tool-images.env` because of it

#### Scenario: The supply-chain job is no longer deferred
- **WHEN** the pipeline definitions are inspected
- **THEN** the supply-chain job is scheduled like every other gate, and the SBOM and signing tool images are pinned

#### Scenario: Digest guard stays green
- **WHEN** the digest guard runs
- **THEN** it exits 0 because every pinned image in `ci/tool-images.env` carries a tag and a sha256 digest

### Requirement: Ordered pipeline stages
The pipeline SHALL declare four ordered stages — a checks stage (lint,
secrets, IaC scan, the Trivy and Grype vulnerability-database prefetches), a
build-and-test stage (build, test, SAST, SCA), an image stage (image build),
and a security stage (container scan, DAST, supply-chain) — and each job SHALL
belong to exactly one of them. A job in a later stage SHALL NOT start until
every earlier-stage job it depends on has succeeded.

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
The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint, the
secret scan, build, tests, static analysis, dependency scan, configuration scan,
image build with staging push, image scan, image promotion, the supply-chain
step, and the Trivy and Grype vulnerability-database prefetches (see the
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
