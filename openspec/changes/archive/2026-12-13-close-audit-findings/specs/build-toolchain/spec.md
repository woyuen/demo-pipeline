# Spec Delta

## MODIFIED Requirements

### Requirement: Pinned scanner tooling

The secret scanner and the static analysis scanner used by the hooks SHALL run
as local binaries pinned through mise (`mise.toml`) with a version and, where
the installation backend supports it, a digest. The same scanners run in CI as
digest-pinned container images declared in the single repository file
`ci/common/tools/tool-images.env`. Every CI tool image SHALL be pinned there as
tag plus sha256 digest. The tools that are not images — Grype, Syft, Cosign,
cdxgen, cyclonedx-cli, and regctl — SHALL have their release version and the
committed sha256 digest of their release asset pinned in the single repository
file `ci/common/tools/tool-versions.list`, and the installers SHALL install
them at job start only after verifying the asset bytes against the committed
digest, in-repo, never against a checksum fetched at runtime: a release's
published checksums travel over the same channel as the asset and prove
nothing about a compromised origin. The installers MAY take a release tarball
from the pipeline's project cache (keyed by the tool version) to avoid
re-downloading it, but SHALL verify the tarball against the committed digest
before use: a missing or failing verification, or a mismatch against a cached
tarball, SHALL fail closed exactly as a failed download does, naming the tool.
The Python gate jobs SHALL run in a digest-pinned Python image
(`PYTHON_IMAGE`) declared in the same file; the local interpreter is pinned
through mise and the project virtualenv holds only the pinned dev tooling. No
image digest literal may appear in a script, hook definition or package
script. The Semgrep rules configuration is the only source of the rule set's
identity: its recorded revision sha is the only revision mechanism — a
configuration without one fails the preparation instead of resolving one —
and its recorded tarball digest is the byte-level pin the rule-set builder
SHALL compare the fetched tarball against, failing closed and naming the pin
when the entry is missing or the fetched bytes differ.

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
- **THEN** it contains `SYFT_VERSION` with `SYFT_SHA256`, `GRYPE_VERSION` with `GRYPE_SHA256`, `COSIGN_VERSION` with `COSIGN_SHA256`, `CDXGEN_CBOM_VERSION` with `CDXGEN_CBOM_SHA256`, `CYCLONEDX_CLI_VERSION` with `CYCLONEDX_CLI_SHA256`, and `REGCTL_VERSION` with `REGCTL_SHA256`, and the supply-chain jobs install their tools at job start from those releases against the committed asset digests, on the pinned base image

#### Scenario: The scanner release assets are verified before use
- **WHEN** an installer finds a Grype, Syft, Cosign, or cdxgen release asset in the project cache or downloads it
- **THEN** it verifies the asset bytes against the committed digest in the pinned version file before anything is installed, and a missing asset, a failed verification, or a mismatch exits non-zero naming the tool and installs nothing

#### Scenario: The regctl release asset is verified before use
- **WHEN** `ci/common/tools/install-regctl.sh` finds the release asset in the project cache or downloads it
- **THEN** it verifies the asset against the committed `REGCTL_SHA256` digest before anything is installed, and a missing asset, a failed verification or a mismatch exits non-zero naming the tool and installs nothing

#### Scenario: A cached tarball is verified before use
- **WHEN** an installer finds a release tarball in the project cache
- **THEN** it verifies the cached tarball against the committed asset digest and installs only when the digest matches; a mismatch fails closed, naming the tool, exactly as a failed download would

#### Scenario: A tampered cached tarball is rejected
- **WHEN** the cached tarball of a tool does not match the committed asset digest
- **THEN** the installer exits non-zero, names the tool, and installs nothing

#### Scenario: The rules tarball is verified against its committed digest
- **WHEN** the rule-set builder fetches the rules tarball of the pinned revision
- **THEN** it compares the fetched bytes' sha256 against the tarball digest recorded in the rules configuration, and a missing digest entry, a failed fetch, or a mismatch fails closed naming the pin, with no rules extracted and no cache entry stamped

#### Scenario: Python image is pinned
- **WHEN** the pinned image file is inspected
- **THEN** it contains a `PYTHON_IMAGE` entry with tag plus sha256 digest, and the preparation and audit jobs run in that image

### Requirement: Implemented gate jobs

The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint,
the secret scan, build, tests, the gate-logic test job, static analysis,
dependency scan, configuration scan, image build with staging push, the
supply-chain step (catalogue, matcher with the image verdict, signing), image
promotion, and the Grype vulnerability-database prefetch (see the per-gate
requirements for their commands and images). The lint job SHALL also run the
type check over the whole compilation universe — the sources, the tests, and
the test configuration — through `pnpm typecheck`: the production build
compiles the sources only, and the test runner transforms without
type-checking, so the lint job is the pipeline's only type-check of the tests.
Every tool-executing gate
SHALL be preceded by a contract-preparation job whose failure fails the
pipeline and prevents the tool job from running. Only the diff-scoped gates'
preparation jobs receive `BASELINE_COMMIT`, declared by the provider adapter;
their tool jobs receive the computed scan arguments through their contracts. A
real job SHALL fail the pipeline when its check fails.

#### Scenario: Clean pipeline passes
- **WHEN** every real job runs on a change with no lint, type, test, secret, analysis, dependency, or configuration finding
- **THEN** each job exits 0 and the pipeline succeeds

#### Scenario: Lint failure blocks
- **WHEN** `pnpm lint` fails
- **THEN** the lint job fails and the pipeline fails

#### Scenario: Type error blocks
- **WHEN** a type error exists in the sources, the test sources, or the test configuration
- **THEN** the lint job exits non-zero and the pipeline fails

#### Scenario: The type-check covers the whole compilation universe
- **WHEN** the lint job runs its type check
- **THEN** it compiles the sources, the tests, and the test configuration through the single `pnpm typecheck` command surface, and no other pipeline job type-checks the tests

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
