# Spec Delta

## ADDED Requirements

### Requirement: The trivial image-flow gates are single jobs

The image build, the SBOM catalogue and the promotion SHALL be single
jobs: each SHALL validate the trivial inputs it consumes fail-closed in
its own POSIX-sh wrapper — naming any missing or malformed input and
exiting non-zero before any tool runs, any artifact is written, or any
registry reference is contacted. These jobs SHALL keep the official tool
images and SHALL carry no gate policy of their own (no flag, threshold or
exit-code mapping beyond the presence-and-format guards of the inputs
they consume). The gates whose preparation parses documents or computes
complete tool argv SHALL keep the contract-driven preparation →
execution model on the pinned Python image.

#### Scenario: A missing registry variable fails the build closed
- **WHEN** the image build starts without a registry variable it consumes
- **THEN** the wrapper exits non-zero naming the variable, and no build, login or push runs

#### Scenario: The catalogue job validates the digest contract
- **WHEN** the SBOM catalogue job starts with a recorded digest that is missing, empty or not a sha256 identity
- **THEN** the wrapper exits non-zero naming `IMAGE_DIGEST`, and the registry is not contacted

#### Scenario: The promotion audits its evidence before the copy
- **WHEN** the promotion job runs
- **THEN** it verifies — before the copy — that every expected evidence report exists and is non-empty and that the digest the build recorded equals the digest the scan consumed; a failed audit exits non-zero, the registry holds no `<commit SHA>` tag for that build, and no pushed-digest artifact is published as evidence of success

## MODIFIED Requirements

### Requirement: Promotion is the only path to the published reference

The workflow SHALL be: build and stage the image, publish the digest as an
artifact, catalogue the staged image by digest and match the catalogue with
the image blocking verdict, produce and sign the SBOM and VEX evidence for
that same digest, and promote it to `<registry image path>:<commit SHA>` only
when the supply-chain step passed. The promotion job SHALL audit the
complete evidence set in the same job — before the copy — and SHALL copy
the staged manifest **by digest** to the commit tag in a single
registry-to-registry transfer, publishing the same manifest, and SHALL
fail closed, naming both digests, when the digest the registry retains for
the promoted tag differs from the staged digest.

#### Scenario: Clean scan allows the promotion
- **WHEN** the supply-chain matcher finds nothing at or above the blocking severity for the staged digest and the supply-chain step succeeded
- **THEN** the promotion job runs, the registry serves `<registry image path>:<commit SHA>`, and the digest it retains for that tag is the staged digest

#### Scenario: Blocking finding stops the promotion
- **WHEN** the matcher pass reports a CRITICAL or HIGH vulnerability that no VEX statement justifies, or the pass could not run to completion
- **THEN** the supply-chain step fails, the promotion job does not run, the registry holds no `<commit SHA>` tag for that build, and the pipeline fails with the matcher's reports published

#### Scenario: Missing supply-chain evidence stops the promotion
- **WHEN** the supply-chain step fails or did not run for the staged digest, or its evidence report is missing or empty
- **THEN** the promotion either never starts (a failed evidence job cancels the pipeline) or fails its in-job audit before the copy; in both cases the registry holds no `<commit SHA>` tag for that build

#### Scenario: Promoted digest equals scanned digest
- **WHEN** the promotion job copies the manifest to the commit tag
- **THEN** it re-reads the digest the registry retains for the promoted tag, and when it differs from the staged digest recorded by the build it exits non-zero naming both digests and no pushed-digest artifact is published as evidence of success

#### Scenario: The promoted image is the scanned image
- **WHEN** the promotion job copies the image
- **THEN** the copy source is the staged manifest addressed **by digest**, so a staging tag moved by a concurrent pipeline cannot change which manifest is promoted

#### Scenario: Nothing is published from a failed build
- **WHEN** the build or staging push fails
- **THEN** no digest artifact is published as evidence of success, the supply-chain and promotion jobs do not run, and the registry holds no `<commit SHA>` tag for that build

### Requirement: Pinned scanner tooling

The secret scanner and the static analysis scanner used by the hooks SHALL run
as local binaries pinned through mise (`mise.toml`) with a version and, where
the installation backend supports it, a digest. The same scanners run in CI as
digest-pinned container images declared in the single repository file
`ci/tool-images.env`. Every CI tool image SHALL be pinned there as tag plus
sha256 digest. The SBOM, VEX and signing tools are not images: their release
versions SHALL be pinned in the single repository file `ci/tool-versions.list`
and installed at job start from checksum-verified releases onto the pinned
base image. The installers MAY take a release tarball from the pipeline's
project cache (keyed by the tool version) to avoid re-downloading it, but
SHALL fetch the release's published checksums file fresh on every run and
verify the tarball against it before use: a missing or failing checksum
fetch, or a checksum mismatch against a cached tarball, SHALL fail closed
exactly as a failed download does, naming the tool. The Python gate jobs
SHALL run in a digest-pinned Python image (`PYTHON_IMAGE`) declared in the
same file; the local interpreter is pinned through mise and the project
virtualenv holds only the pinned dev tooling. No image digest literal may
appear in a script, hook definition or package script; the Semgrep rules
digest lives only in the Semgrep rules configuration.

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
- **WHEN** the static analysis scanner scans during a hook
- **THEN** it scans with the rule groups declared in the Semgrep rules configuration, downloaded from the official semgrep-rules repository at the recorded digest (cache at most 3 days old, shared between developer and CI), and sends no source code off the machine

#### Scenario: SBOM and signing tools are pinned
- **WHEN** the pinned version file is inspected
- **THEN** it contains `SYFT_VERSION`, `GRYPE_VERSION` and `COSIGN_VERSION`, and the supply-chain jobs install the tools at job start from those releases, verified against each release's published checksums file, on the pinned base image

#### Scenario: A cached tarball is verified before use
- **WHEN** an installer finds a release tarball in the project cache and fetches the release's published checksums file
- **THEN** it verifies the cached tarball against that fresh checksums file and installs only when the checksum matches; a mismatch or a failed checksum fetch fails closed, naming the tool, exactly as a failed download would

#### Scenario: A tampered cached tarball is rejected
- **WHEN** the cached tarball of a tool does not match the release's freshly fetched checksums file
- **THEN** the installer exits non-zero, names the tool, and installs nothing

#### Scenario: Python image is pinned
- **WHEN** the pinned image file is inspected
- **THEN** it contains a `PYTHON_IMAGE` entry with tag plus sha256 digest, and the preparation and audit jobs run in that image

### Requirement: Images referenced through variables

Every `image:` the pipeline pulls SHALL come from a variable defined once in
the root `variables:` block, whose value is the digest-pinned reference in
`ci/tool-images.env` (`NODE_IMAGE`, `SEMGREP_IMAGE`, `KINGFISHER_IMAGE`,
`SKOPEO_IMAGE`, `PYTHON_IMAGE`). Defining the reference once avoids
repeating the digest across job modules.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

#### Scenario: The promotion's image is a root variable
- **WHEN** the promotion job runs
- **THEN** its image comes from the root `SKOPEO_IMAGE` variable, whose value `ci/tool-images.env` pins as tag plus sha256 digest

## REMOVED Requirements

(None.)
