# Spec Delta

## MODIFIED Requirements

### Requirement: Push hook gate
The git push hook (lefthook) SHALL run in parallel `pnpm lint`,
`pnpm typecheck`, `pnpm test`, the secret scan limited to the changes made
since the baseline commit, and the static application security analysis
likewise, both invoked through the committed local gate entry. The baseline is
resolved by `ci/common/wrappers/baseline-commit.sh` (the merge-base of the
trunk and HEAD; CI platforms inject theirs, e.g.
`CI_MERGE_REQUEST_DIFF_BASE_SHA`). When no baseline resolves, the secret scan
covers the full git history and the static analysis the whole tree. Any
reported finding MUST block the push; findings on code untouched since the
baseline are not reported at all, so pre-existing findings on old code pass.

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
- **WHEN** `ci/common/tools/tool-images.env` contains a reference without `@sha256:` (validated by the digest guard, `PYTHONPATH=ci/common python3 -m gates.check_digests`), or the Semgrep rules configuration carries a malformed digest
- **THEN** the gate exits non-zero and names the offending entry

#### Scenario: Unresolvable rules source blocks
- **WHEN** the Semgrep rules cache is empty and the pinned rules source is unreachable
- **THEN** the analysis gate exits non-zero with a message naming the prerequisite

#### Scenario: Per-check summary is printed
- **WHEN** the pre-push hook finishes
- **THEN** one line per check is printed with its pass/fail result and the exit status is non-zero if any failed

### Requirement: Pinned scanner tooling

The secret scanner and the static analysis scanner used by the hooks SHALL run
as local binaries pinned through mise (`mise.toml`) with a version and, where
the installation backend supports it, a digest. The same scanners run in CI as
digest-pinned container images declared in the single repository file
`ci/common/tools/tool-images.env`. Every CI tool image SHALL be pinned there as
tag plus sha256 digest. The SBOM, VEX and signing tools are not images: their
release versions SHALL be pinned in the single repository file
`ci/common/tools/tool-versions.list` and installed at job start from
checksum-verified releases onto the pinned base image. The promotion tool is not
an image either: regctl's release version and the committed sha256 digest of
its release asset SHALL be pinned in the same file and installed at job start
by `ci/common/tools/install-regctl.sh` — the release publishes no checksums
sidecar, so the integrity pin is the committed digest, verified in-repo and
never fetched at runtime. The installers MAY take a release tarball from the
pipeline's project cache (keyed by the tool version) to avoid re-downloading
it, but SHALL verify the tarball against its fresh checksums file or the
committed digest before use: a missing or failing verification, or a mismatch
against a cached tarball, SHALL fail closed exactly as a failed download does,
naming the tool. The Python gate jobs SHALL run in a digest-pinned Python image
(`PYTHON_IMAGE`) declared in the same file; the local interpreter is pinned
through mise and the project virtualenv holds only the pinned dev tooling. No
image digest literal may appear in a script, hook definition or package
script; the Semgrep rules digest lives only in the Semgrep rules configuration,
whose recorded digest is the only revision mechanism — a rules configuration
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
- **WHEN** `ci/common/tools/install-regctl.sh` finds the release asset in the project cache or downloads it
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

### Requirement: Provider adapter boundary
The pipeline configuration SHALL be a thin provider adapter per CI provider —
GitLab (`.gitlab-ci.yml` plus job modules under `ci/gitlab/`), GitHub (workflow
files under `.github/workflows/` plus its provider plumbing under
`.github/scripts/`) — that wires jobs to the provider-agnostic scripts under
`ci/common/` and to the pnpm scripts and carries no scan, gate, or threshold
logic of its own. The shared tree under `ci/common/` SHALL hold no
provider-specific script: a script that speaks a provider mechanism — the
GitHub runner's environment file, the `gh` CLI, a provider's emulator — lives
in that provider's adapter home, never in the shared tree. Wiring a new
provider SHALL require adding that provider's adapter files; it MAY extend the
shared guards' coverage of adapter files (the image-pinning rule's patterns,
the schema check's globs, the wiring tests) and MAY add policy-free
provider-plumbing helpers under its own adapter home. It SHALL NOT change the
gate modules, execution wrappers, installers, or the pnpm command surface.

#### Scenario: YAML holds no gate logic
- **WHEN** `.gitlab-ci.yml` is inspected
- **THEN** every scanning or gating step it runs is a call to a script under `ci/common/` or a pnpm script, and no severity threshold, exit-code mapping, or scanner invocation is written inline in the YAML

#### Scenario: Gates are the same commands used locally
- **WHEN** the pipeline runs the lint, test, secret, or analysis gate
- **THEN** it invokes the same `pnpm` script or `ci/common/` script the local hooks invoke, with no provider-specific variant

#### Scenario: The second adapter reuses the same files unchanged
- **WHEN** the GitHub workflow is inspected
- **THEN** every gate step is the identical command the GitLab adapter and the local hooks run, and no `ci/common/` gate module, wrapper, or installer was modified or duplicated for GitHub

#### Scenario: Wiring a provider extends the guards, never the gates
- **WHEN** a change wires a new CI provider
- **THEN** the shared guards' coverage extends to that provider's adapter files, and no gate module, execution wrapper, installer, or pnpm script changes in the same change

#### Scenario: The shared tree holds no provider plumbing
- **WHEN** the guard suites inspect the repository tree
- **THEN** every script under `ci/common/` references no provider mechanism — no GitHub runner environment file, no `gh` CLI, no provider emulator — the GitLab job modules and the local emulation entry live under `ci/gitlab/`, and the GitHub contract loader and the transient-artifact prune live under `.github/scripts/`

### Requirement: Adapter schema is validated before commit
Every provider adapter SHALL be validated against its platform's schema in the
pre-commit hook: a staged file matching `*gitlab-ci*.yml` or `ci/gitlab/*.yml`
against the pinned `check-jsonschema` builtin `vendor.gitlab-ci` schema, and a
staged file under `.github/workflows/` against the same pinned
`check-jsonschema` builtin `vendor.github-workflows` schema. The checks SHALL
run offline and SHALL block the commit on any schema error, naming the
offending keys.

#### Scenario: Valid adapter commits
- **WHEN** a staged `*gitlab-ci*.yml` file conforms to the GitLab CI schema
- **THEN** the check exits 0 and the commit proceeds

#### Scenario: Invalid adapter blocks the commit
- **WHEN** a staged `*gitlab-ci*.yml` file has an unknown top-level job key or a malformed job field
- **THEN** the check exits non-zero, names the offending keys, and the commit aborts

#### Scenario: Valid workflow commits
- **WHEN** a staged `.github/workflows/*.yml` file conforms to the vendored GitHub-workflow schema
- **THEN** the check exits 0 and the commit proceeds

#### Scenario: Invalid workflow blocks the commit
- **WHEN** a staged `.github/workflows/*.yml` file declares an unknown job key or a malformed step field
- **THEN** the check exits non-zero, names the offending keys, and the commit aborts

#### Scenario: Non-matching files skip the check
- **WHEN** only files that match neither adapter's glob are staged
- **THEN** no schema check runs

### Requirement: Adapter images are digest-checked
Every image reference the pipelines pull SHALL be an immutable `tag@sha256`
identity, in every form either adapter declares: GitLab `image:` lines (inline
and `name:` mapping) and GitHub job container or runtime-invoked image
references. The check is a repository-owned Semgrep rule
(`ci/common/semgrep/pipeline-images.yml`) added as a second config to the
existing SAST gate, so the hook and CI enforce it identically. A variable
reference (`$VAR` on GitLab, a workflow env reference on GitHub) is accepted
because the root `variables:` block / the workflow-level `env:` block carries
the pinned digest. A bare or floating tag SHALL fail the gate.

#### Scenario: Bare pipeline image is rejected
- **WHEN** the pipeline or an include declares an `image:` (inline or `name:` form) with a bare or floating tag
- **THEN** the SAST gate exits non-zero and the finding names `gitlab-ci-image-tag-digest`

#### Scenario: Pinned or variable images pass
- **WHEN** every `image:` is `tag@sha256` or references a variable
- **THEN** the rule reports no finding and the gate exits 0

#### Scenario: A job key is not an image line
- **WHEN** a job whose name contains `image` (for example `image-build:`) has no `image:` key
- **THEN** the rule reports no finding

#### Scenario: Bare workflow container image is rejected
- **WHEN** a workflow declares a job container image (or a runtime-invoked image) with a bare or floating tag
- **THEN** the SAST gate exits non-zero and the finding names the image-pinning rule

### Requirement: Images referenced through variables

The pipeline YAML files SHALL reference tool images only through the root
variables block, whose values `ci/common/tools/tool-images.env` pins as tag
plus sha256 digest (`SEMGREP_IMAGE`, `KINGFISHER_IMAGE`, `TRIVY_IMAGE`,
`BUILDAH_IMAGE`, `PYTHON_IMAGE`). Defining the reference once avoids drift
between the workflow files and the pinned identities; the promotion job's
hosting image is the pinned `ALPINE_IMAGE`, the same base the supply-chain
jobs run their tools on.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

#### Scenario: Promotion hosting uses the supply-chain base
- **WHEN** the promotion job's image configuration is inspected in either adapter
- **THEN** it references the pinned `ALPINE_IMAGE` base — through the runtime fallback invocation chained with the installer and the wrapper — and the pinned image file carries no promotion-tool image entry

### Requirement: Modular pipeline includes
The pipeline SHALL be split into a root `.gitlab-ci.yml` (stages, image
variables, includes) and job modules under `ci/gitlab/` pulled in through
`include: local:`. Every module SHALL be schema-valid on its own and SHALL be
covered by the image-pinning rule, so a bare tag in any include fails exactly
as in the root.

#### Scenario: Root wires modules by include
- **WHEN** the root pipeline is inspected
- **THEN** it declares the stages and image variables and includes the modules under `ci/gitlab/`, with no job body of its own

#### Scenario: Rule covers included modules
- **WHEN** an included module declares a bare tag
- **THEN** the SAST gate reports it

### Requirement: Image build tooling is pinned
The image build SHALL run inside a digest-pinned buildah image recorded in the
single pinned image source `ci/common/tools/tool-images.env`, exposed to the
pipeline as a root variable defined once in the root `variables:` block. The
digest guard SHALL require that entry and SHALL fail, naming it, when it is
missing, a bare tag, or otherwise malformed. No image digest literal MAY appear
in the build script or in the job definition.

#### Scenario: Pinned build image
- **WHEN** the pinned image file is inspected
- **THEN** it contains `BUILDAH_IMAGE=quay.io/buildah/stable:<tag>@sha256:<64 hex>`, the root `variables:` block defines `BUILDAH_IMAGE` with that same reference, and the `docker-build` job references it as `$BUILDAH_IMAGE`

#### Scenario: Missing build image pin fails the guard
- **WHEN** the `BUILDAH_IMAGE` entry is removed from the pinned image file and the digest guard runs
- **THEN** the digest guard exits non-zero with a message naming `BUILDAH_IMAGE`

#### Scenario: Bare build image tag fails the guard
- **WHEN** `BUILDAH_IMAGE` is set to a bare tag such as `quay.io/buildah/stable:latest` and the digest guard runs
- **THEN** the digest guard exits non-zero with a message naming the malformed reference

### Requirement: Promotion is the only path to the published reference

The workflow SHALL be: build and stage the image, publish the digest as an
artifact, catalogue the staged image by digest and match the catalogue with
the image blocking verdict, produce and sign the SBOM and VEX evidence for
that same digest, and promote it to `<registry image path>:<commit SHA>` only
when the supply-chain step passed. The promotion job SHALL audit the complete
evidence set in the same job — before the copy — and SHALL copy the staged
manifest **by digest** to the commit tag in a single registry-to-registry
transfer performed by the release-pinned regctl binary (installed at job start
from `ci/common/tools/install-regctl.sh`, the version and the committed asset
digest pinned in `ci/common/tools/tool-versions.list`), publishing the same
manifest, and SHALL fail closed, naming both digests, when the digest the
registry retains for the promoted tag differs from the staged digest.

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

#### Scenario: The promotion tool is pinned by release, not by image
- **WHEN** the promotion job's tool installation is inspected
- **THEN** regctl comes from `ci/common/tools/install-regctl.sh` at the version and the committed asset digest pinned in `ci/common/tools/tool-versions.list`, the cached release asset is verified against that committed digest before installation, and no skopeo image pin exists anywhere in the repository

#### Scenario: Nothing is published from a failed build
- **WHEN** the build or staging push fails
- **THEN** no digest artifact is published as evidence of success, the supply-chain and promotion jobs do not run, and the registry holds no `<commit SHA>` tag for that build

### Requirement: Every job runs in its pinned image
Every workflow job SHALL run its gates inside the same digest-pinned image
its GitLab counterpart uses, declared as the literal identical entry of
`ci/common/tools/tool-images.env` — for the container-hosted jobs (the
platform rejects the `env` context in `container.image`), for the images
invoked through the container runtime, and for the image inputs the
invocation composites receive alike. The wiring suite SHALL enforce the parity
entry-for-entry. Where GitHub's runner cannot host that image as a job
container (a musl base or a shell the runner cannot drive), the job SHALL
execute the same image through the container runtime on the runner, with the
committed scripts running inside it unchanged.

#### Scenario: Single source of image identity
- **WHEN** the workflow's image declarations are compared with `ci/common/tools/tool-images.env`
- **THEN** every image reference — each job container, each runtime invocation, and each invocation composite's image input — is the identical pinned entry of the variable its job maps to, and the workflow declares no workflow-level image `env` block

#### Scenario: Gates execute inside the pinned image
- **WHEN** a job whose pinned image cannot host the runner's job shell runs
- **THEN** the job runs on the GitHub-hosted runner, invokes the same pinned entry through the container runtime, and the committed scripts execute inside that container — no gate ever runs outside a pinned image

#### Scenario: Pinned images pass
- **WHEN** every workflow job's image reference, including every composite input value, is the literal pinned entry
- **THEN** the image-pinning rule reports no finding for the workflow

### Requirement: The artifact classification is one committed source
The transient/evidence classification SHALL live in one committed data file
under `ci/common/`, naming every transient artifact on both providers. It
SHALL be the cleanup's only deletion list, and the hermetic wiring suites of
both adapters SHALL assert that every artifact declaration in the GitLab job
modules and every named upload in the GitHub workflows is classified and
matches it.

#### Scenario: Both adapters conform offline
- **WHEN** the wiring suites run offline against the committed pipeline definitions
- **THEN** every transient declaration carries its window, every evidence declaration carries none, and both match the committed classification

#### Scenario: An unclassified artifact fails the suites
- **WHEN** a job module gains an artifact declaration with no classification entry
- **THEN** the wiring suites fail naming the unclassified declaration

#### Scenario: The conformance check is verified against a bad sample
- **WHEN** the wiring suites run against a deliberately misclassified sample (an evidence artifact marked transient, a transient declaration missing its window)
- **THEN** they fail naming the sample

### Requirement: The GitLab adapter runs locally through a pinned emulator
The repository SHALL provide a committed local entry that runs the GitLab
adapter's own pipeline files with a pinned emulator — `gitlab-ci-local` over
`.gitlab-ci.yml` with its includes — invoked through a pnpm script with
optional job-name selection. The entry SHALL be a thin policy-free wrapper
under `ci/gitlab/` that composes the invocation and holds no gate flag,
threshold, or exit-code mapping of its own; no adapter file, gate module,
execution wrapper, or installer MAY change for the emulation. The GitHub
adapter has no local emulator: its structure is enforced by the hermetic
wiring suite, and its platform facts are proven on real runs.

#### Scenario: The local entry runs the repository's own adapter
- **WHEN** the local entry is inspected or run
- **THEN** it points the pinned emulator at the committed GitLab adapter files unchanged, and every emulated job runs the identical committed command its provider counterpart runs

#### Scenario: Job selection is passed through
- **WHEN** the local entry runs with job names as arguments, against a stubbed emulator
- **THEN** the emulator receives exactly those job names; with no argument it receives none, meaning every job

#### Scenario: The emulator is pinned like the local tooling
- **WHEN** the local tool pins are inspected
- **THEN** the emulator is pinned through the local tool manager with a checksum-verified backend version, and an unpinned or floating emulator reference fails the guard tests
