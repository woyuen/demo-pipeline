# Spec Delta

## MODIFIED Requirements

### Requirement: Pinned scanner tooling

The secret scanner and the static analysis scanner used by the hooks SHALL run
as local binaries pinned through mise (`mise.toml`) with a version and, where
the installation backend supports it, a digest. The same scanners run in CI as
digest-pinned container images declared in the single repository file
`ci/tool-images.env`. Every CI tool image SHALL be pinned there as tag plus
sha256 digest. The SBOM, VEX and signing tools are not images: their release
versions SHALL be pinned in the single repository file `ci/tool-versions.list`
and installed at job start from checksum-verified releases onto the pinned
base image. The promotion tool is not an image either: regctl's release
version and the committed sha256 digest of its release asset SHALL be pinned
in the same file and installed at job start by `ci/install-regctl.sh` — the
release publishes no checksums sidecar, so the integrity pin is the
committed digest, verified in-repo and never fetched at runtime. The
installers MAY take a release tarball from the pipeline's project cache
(keyed by the tool version) to avoid re-downloading it, but SHALL verify the
tarball against its fresh checksums file or the committed digest before use:
a missing or failing verification, or a mismatch against a cached tarball,
SHALL fail closed exactly as a failed download does, naming the tool. The
Python gate jobs SHALL run in a digest-pinned Python image (`PYTHON_IMAGE`)
declared in the same file; the local interpreter is pinned through mise and
the project virtualenv holds only the pinned dev tooling. No image digest
literal may appear in a script, hook definition or package script; the
Semgrep rules digest lives only in the Semgrep rules configuration, whose
recorded digest is the only revision mechanism — a rules configuration
without a recorded digest fails the preparation instead of resolving one.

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
- **THEN** it scans with the rule groups declared in the Semgrep rules configuration, taken from the rule-set cache entry the configuration's recorded digest addresses, and sends no source code off the machine

#### Scenario: The rule-set cache is keyed on the pin
- **WHEN** a pipeline or a local run rebuilds the rule set
- **THEN** a cache entry keyed on the committed rules configuration is reused without re-downloading or re-filtering the rules, and an empty, corrupt or missing entry rebuilds it from the recorded digest — no run resolves a rules revision through the network

#### Scenario: Staged prose stays out of the hook scan
- **WHEN** the local SAST gate runs over staged paths
- **THEN** prose paths are filtered before the scan target is computed, a staged set with no scannable path exits 0 naming that nothing scannable was staged, and the scan tool never receives a prose file the gate's declared exclusion already covers

#### Scenario: SBOM, signing and promotion tools are pinned
- **WHEN** the pinned version file is inspected
- **THEN** it contains `SYFT_VERSION`, `GRYPE_VERSION`, `COSIGN_VERSION`, and `REGCTL_VERSION` with `REGCTL_SHA256`, the supply-chain jobs install their tools at job start from those releases (the checksum-verified ones against each release's published checksums file, regctl against the committed asset digest), on the pinned base image

#### Scenario: The regctl release asset is verified before use
- **WHEN** `ci/install-regctl.sh` finds the release asset in the project cache or downloads it
- **THEN** it verifies the asset against the committed `REGCTL_SHA256` digest before anything is installed, and a missing asset, a failed verification or a mismatch exits non-zero naming the tool and installs nothing

#### Scenario: A cached tarball is verified before use
- **WHEN** an installer finds a release tarball in the project cache and fetches the release's published checksums file
- **THEN** it verifies the cached tarball against that fresh checksums file and installs only when the checksum matches; a mismatch or a failed checksum fetch fails closed, naming the tool, exactly as a failed download would

#### Scenario: A tampered cached tarball is rejected
- **WHEN** the cached tarball of a tool does not match the release's freshly fetched checksums file
- **THEN** the installer exits non-zero, names the tool, and installs nothing

#### Scenario: Python image is pinned
- **WHEN** the pinned image file is inspected
- **THEN** it contains a `PYTHON_IMAGE` entry with tag plus sha256 digest, and the preparation and audit jobs run in that image

### Requirement: Gate reports are published by the pipeline

The SCA and IaC jobs SHALL publish their reports as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing dependency gate keeps its report
- **WHEN** the SCA job fails on a blocking finding
- **THEN** `reports/grype-sca.sarif` and `reports/grype-sca.json` are available as pipeline artifacts

#### Scenario: Failing configuration gate keeps its report
- **WHEN** the IaC job fails on a blocking finding
- **THEN** `reports/trivy-iac.sarif` is available as a pipeline artifact — the configuration scan runs a blocking verdict pass and a published-report pass and produces no additional report file

### Requirement: Images referenced through variables

The pipeline YAML files SHALL reference tool images only through the root
variables block, whose values `ci/tool-images.env` pins as tag plus
sha256 digest (`SEMGREP_IMAGE`, `KINGFISHER_IMAGE`, `TRIVY_IMAGE`,
`BUILDAH_IMAGE`, `PYTHON_IMAGE`). Defining the reference once avoids
drift between the workflow files and the pinned identities; the promotion
job's hosting image is the pinned `ALPINE_IMAGE`, the same base the
supply-chain jobs run their tools on.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

#### Scenario: Promotion hosting uses the supply-chain base
- **WHEN** the promotion job's image configuration is inspected in either adapter
- **THEN** it references the pinned `ALPINE_IMAGE` base — through the runtime fallback invocation chained with the installer and the wrapper — and the pinned image file carries no promotion-tool image entry

## REMOVED Requirements

### Requirement: Vulnerability database is prefetched once and cached for 18 hours

The 18-hour prefetch behavior moves to `supply-chain-database`, the
capability dedicated to it: its requirement states the window, the stamp
discipline and the contract the prefetch publishes, for both consuming
gates. `build-toolchain` keeps only its distinct provider-declaration
requirement ("The vulnerability-database prefetch is declared per
workflow"), which states where each provider wires the prefetch job.
