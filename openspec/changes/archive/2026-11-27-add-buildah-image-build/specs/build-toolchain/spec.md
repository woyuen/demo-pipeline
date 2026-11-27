# Spec Delta

## MODIFIED Requirements

### Requirement: Implemented gate jobs
The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint, the
secret scan, build, tests, static analysis, dependency scan, configuration scan,
image build with staging push, image scan, image promotion, and the
vulnerability-database prefetch (see the per-gate requirements for their
commands and images). Only diff-scoped gates receive `BASELINE_COMMIT`. A real
job SHALL fail the pipeline when its check fails.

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

#### Scenario: Promotion failure blocks
- **WHEN** the registry rejects the promotion pull or push, or the promoted digest differs from the scanned digest
- **THEN** the `docker-promote` job exits non-zero and the pipeline fails

#### Scenario: Database prefetch applies no gate
- **WHEN** the vulnerability-database prefetch is inspected
- **THEN** it only makes the database available and applies no severity threshold of its own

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
- **THEN** each names the artifact it will produce (the SPDX and CycloneDX SBOM and the OpenVEX and CycloneDX VEX for the supply-chain job, the ZAP report for DAST)

#### Scenario: Deferred tools stay out of the pinned image file
- **WHEN** the deferred stages are inspected
- **THEN** the DAST and supply-chain jobs are declared and none of their tool images (ZAP, Syft, Cosign) appears in `ci/tool-images.env` because of them

#### Scenario: Digest guard stays green
- **WHEN** the digest guard runs
- **THEN** it exits 0 because every pinned image in `ci/tool-images.env` carries a tag and a sha256 digest

## ADDED Requirements

### Requirement: Image build tooling is pinned
The image build SHALL run inside a digest-pinned buildah image recorded in the
single pinned image source `ci/tool-images.env`, exposed to the pipeline as a
root variable defined once in the root `variables:` block. The digest guard
SHALL require that entry and SHALL fail, naming it, when it is missing, a bare
tag, or otherwise malformed. No image digest literal MAY appear in the build
script or in the job definition.

#### Scenario: Pinned build image
- **WHEN** the pinned image file is inspected
- **THEN** it contains `BUILDAH_IMAGE=quay.io/buildah/stable:<tag>@sha256:<64 hex>`, the root `variables:` block defines `BUILDAH_IMAGE` with that same reference, and the `docker-build` job references it as `$BUILDAH_IMAGE`

#### Scenario: Missing build image pin fails the guard
- **WHEN** the `BUILDAH_IMAGE` entry is removed from the pinned image file and the digest guard runs
- **THEN** the digest guard exits non-zero with a message naming `BUILDAH_IMAGE`

#### Scenario: Bare build image tag fails the guard
- **WHEN** `BUILDAH_IMAGE` is set to a bare tag such as `quay.io/buildah/stable:latest` and the digest guard runs
- **THEN** the digest guard exits non-zero with a message naming the malformed reference

### Requirement: Image build script stages the image and records the registry digest
The provider-agnostic build script SHALL build the production image from the
repository `Dockerfile`, push it to `<registry image path>:staging` with the
per-job ephemeral credentials, and record the digest the registry retained for
that push in `reports/image-digest.txt` and `reports/image.env`. All of them
SHALL be produced only when the build, the push and the digest read succeeded.
The build step SHALL NOT create the final `<commit SHA>` reference or any tag
other than `staging`.

#### Scenario: Successful build stages the image and publishes the digest
- **WHEN** the build script runs with a reachable registry and valid per-job credentials
- **THEN** it exits 0, the registry holds the image under `<registry image path>:staging`, and it writes `reports/image-digest.txt` holding `sha256:<64 hex>` and `reports/image.env` holding `IMAGE_DIGEST=sha256:<64 hex>`, both naming the digest the registry retained for the staged image

#### Scenario: The recorded digest is the registry-retained digest
- **WHEN** the staging push completes
- **THEN** the script reads the digest from the push result, which is the digest the registry retains for the pushed manifest, and not from the local image record, whose digest buildah mutates on export and push

#### Scenario: Missing digest fails closed
- **WHEN** the push succeeds but reports no sha256 digest
- **THEN** the script exits non-zero, names the missing digest, and writes neither artifact

#### Scenario: The build creates no final reference
- **WHEN** the staging push is inspected
- **THEN** the build step pushed only `<registry image path>:staging` and never `<commit SHA>`, `latest`, or any tag that is not `staging`

#### Scenario: No credential leaks into output
- **WHEN** the script runs with credentials supplied in the environment
- **THEN** the password reaches the registry client on standard input and appears in no command argument, log line, or artifact

### Requirement: Promotion is the only path to the published reference
The workflow SHALL be: build and stage the image, publish the digest as an
artifact, scan the staged image by digest from the registry, and promote it to
`<registry image path>:<commit SHA>` only when the scan passed. The promotion
SHALL pull the staged image by digest, publish the same manifest under the
commit tag, and SHALL fail closed, naming both digests, when the digest the
registry retains for the promoted tag differs from the scanned digest.

#### Scenario: Clean scan allows the promotion
- **WHEN** the container scan of the staged image finds nothing at or above the blocking severity
- **THEN** the promotion job runs, the registry serves `<registry image path>:<commit SHA>`, and the digest it retains for that tag is the scanned digest

#### Scenario: Blocking finding stops the promotion
- **WHEN** the container scan finds a CRITICAL or HIGH vulnerability that no VEX statement justifies, or the scan could not run to completion
- **THEN** the promotion job does not run, the registry holds no `<commit SHA>` tag for that build, and the pipeline fails with the scan report published

#### Scenario: Promoted digest equals scanned digest
- **WHEN** the promotion job pushes the commit tag
- **THEN** it re-reads the digest the registry retains for the promoted tag, and when it differs from the scanned digest it exits non-zero naming both digests and no pushed-digest artifact is published as evidence of success

#### Scenario: The promoted image is the scanned image
- **WHEN** the promotion job fetches the image
- **THEN** it pulls the staged image by digest, so a staging tag moved by a concurrent pipeline cannot change which manifest is promoted

#### Scenario: Nothing is published from a failed build
- **WHEN** the build or staging push fails
- **THEN** no digest artifact is published as evidence of success, the scan and promotion jobs do not run, and the registry holds no `<commit SHA>` tag for that build

### Requirement: Container scan consumes the prefetched database and the registry image
The image scan SHALL scan the staged image **by digest**
(`<registry image path>@sha256:<IMAGE_DIGEST>`) as stored in the registry, and
SHALL NOT rebuild or re-load the image. It SHALL consume the vulnerability
database prefetched by the pipeline and SHALL NOT download one itself. A scan
that starts without a prefetched database SHALL fail closed, naming the missing
database, rather than scanning with an empty or outdated set of vulnerability
data.

#### Scenario: The scan target is the staged digest
- **WHEN** the image scan runs
- **THEN** the scanner is pointed at `<registry image path>@sha256:<IMAGE_DIGEST>`, never at a rebuilt image or a tag

#### Scenario: Prefetched database is used
- **WHEN** the image scan runs after the vulnerability-database prefetch succeeded
- **THEN** it reads that database from its cache location and performs no database download

#### Scenario: Missing database fails closed
- **WHEN** the image scan starts with no prefetched database in its cache location
- **THEN** it exits non-zero, names the missing database, and writes no report claimed as complete

### Requirement: Image tag identifies the published build
The published image SHALL carry an immutable tag derived from the commit under
build, SO THAT concurrent pipelines never overwrite each other's reference.
The digest, not the tag, SHALL remain the identity published to later stages.
The `staging` tag is the intra-pipeline handoff only: later stages SHALL
address the image by digest and SHALL NOT consume the `staging` tag.

#### Scenario: Commit-derived tag
- **WHEN** the promotion job publishes the image for a commit
- **THEN** the published reference is `<registry image path>:<commit SHA>`, the tag being the full commit SHA

#### Scenario: No floating tag is published
- **WHEN** the published reference is inspected
- **THEN** the pipeline never publishes or overwrites `latest` or any published tag that is not derived from the commit under build, and the only other tag it writes is `staging`

#### Scenario: Later stages consume the digest
- **WHEN** a stage after the promotion consumes the image
- **THEN** it addresses the image by its digest, never by the `staging` tag

### Requirement: Image build fails closed without prerequisites
The build script SHALL exit non-zero with a message naming the missing
prerequisite when the `Dockerfile` is missing or the image build itself fails.
When registry configuration or credentials are required it SHALL fail closed,
naming the missing value, before any build starts. It SHALL never publish a
placeholder digest or fall back to another registry.

#### Scenario: Missing Dockerfile
- **WHEN** no `Dockerfile` exists at the repository root
- **THEN** the script exits non-zero and names the missing file

#### Scenario: Build error blocks
- **WHEN** the buildah build exits non-zero
- **THEN** the script exits non-zero and writes no digest artifact

#### Scenario: Missing registry configuration
- **WHEN** the registry address, the registry image path, the registry user or the registry password is unset
- **THEN** the script exits non-zero, names the unset variable, and performs no build and no push

#### Scenario: Registry rejects the credentials
- **WHEN** the registry rejects the login during the staging push
- **THEN** the script exits non-zero, names the failed authentication, and writes no digest artifact

### Requirement: Registry credentials are ephemeral
Every registry authentication SHALL use the per-job, platform-provided registry
credentials. The password SHALL never appear as a command argument, in a
pipeline variable, or in a committed file: buildah SHALL receive it on standard
input and the scanner through its documented environment variable. No
long-lived registry credential, and no project-level password variable, MAY be
required for a pipeline to push, scan or promote.

#### Scenario: Ephemeral per-job credentials
- **WHEN** a job authenticates to the GitLab Container Registry
- **THEN** it uses the credentials the platform generates for that job and they expire with the job

#### Scenario: Credential passed out of band
- **WHEN** the build or promotion job authenticates with buildah
- **THEN** the password reaches `buildah login --password-stdin` on standard input, and when the scan job authenticates with the scanner, the password reaches it through the scanner's documented environment variable read from the platform-provided job variable

#### Scenario: Credential appears in no argument, log, or artifact
- **WHEN** any registry-authenticated job runs with credentials supplied in the environment
- **THEN** the password value appears in no command argument, log line, or artifact

#### Scenario: Authentication failure blocks
- **WHEN** the registry rejects the credentials
- **THEN** the job exits non-zero, names the failed authentication, and performs no push

### Requirement: Image digests are published by the pipeline
The build job SHALL publish `reports/image-digest.txt` and `reports/image.env`
as pipeline artifacts, and the promotion job SHALL publish the digest the
registry retains for the promoted tag (`reports/pushed-image-digest.txt` and
`reports/pushed-image.env`), both even when their job fails, so later stages
and a failing run share the same evidence. A job that succeeded without
publishing its digest artifact SHALL be treated as a defect, not as a pass
with missing evidence.

#### Scenario: Build artifacts on failure
- **WHEN** the build job fails after producing a digest
- **THEN** both digest artifacts are attached to the pipeline for inspection

#### Scenario: Promotion digest retained on failure
- **WHEN** the promotion job fails after the registry retained a digest
- **THEN** the pushed-digest artifacts it recorded are attached to the pipeline for inspection

#### Scenario: Artifact publication on success
- **WHEN** the build and promotion jobs succeed
- **THEN** `reports/image-digest.txt`, `reports/image.env`, `reports/pushed-image-digest.txt` and `reports/pushed-image.env` are available to later stages of the same pipeline
