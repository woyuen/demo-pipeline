# build-toolchain Specification

## Purpose

Defines the single command surface, hook gate, runtime configuration contract,
distroless production image and migration baseline that every later feature and
every pipeline stage builds on, so automation never depends on raw tool
invocations and expensive local checks never hide a failure.

## Requirements

### Requirement: Unified command surface
The project SHALL expose exactly these package scripts, behaving identically
for a developer and for any automation: `pnpm lint`, `pnpm typecheck`,
`pnpm test`, `pnpm build` (production artifact in `dist/`), `pnpm start`
(development watch server running the TypeScript sources), and `pnpm serve`
(the production artifact). Each MUST exit 0 on success and non-zero on
failure. No document, hook, or pipeline step may call the underlying tools
directly.

#### Scenario: Green project passes every script
- **WHEN** `pnpm lint`, `pnpm typecheck`, `pnpm test`, and `pnpm build` run on the unmodified repository
- **THEN** each command exits 0

#### Scenario: Lint failure blocks
- **WHEN** a source file contains a formatting or lint violation and `pnpm lint` runs
- **THEN** the command exits non-zero and reports the offending file

#### Scenario: Type error blocks
- **WHEN** a source file contains a type error and `pnpm typecheck` runs
- **THEN** the command exits non-zero and `pnpm build` also fails

#### Scenario: Failing test blocks
- **WHEN** a test assertion is unsatisfied and `pnpm test` runs
- **THEN** the command exits non-zero

### Requirement: Build and start scripts
`pnpm build` SHALL produce the production artifact in `dist/` from clean
sources. `pnpm serve` SHALL run that artifact with no development tooling in
the runtime path. `pnpm start` SHALL run the TypeScript sources with file
watching for local development.

#### Scenario: Serve runs the built artifact
- **WHEN** `pnpm build` succeeds and `pnpm serve` runs
- **THEN** the process serves HTTP from `dist/` and exits non-zero if `dist/` is missing

#### Scenario: Start watches the sources
- **WHEN** `pnpm start` runs
- **THEN** the development server serves the health contract from the TypeScript sources and restarts when a source file changes

### Requirement: TypeScript strict ES modules
All application source SHALL be TypeScript in strict mode, compiled and run as
ES modules on Node.js 26. Type checking MUST NOT emit files; `pnpm build` MUST
emit a runnable artifact into `dist/` from clean sources.

#### Scenario: Clean build artifact
- **WHEN** `dist/` does not exist and `pnpm build` runs
- **THEN** the command exits 0 and `dist/` contains the runnable server artifact

#### Scenario: Typecheck leaves no output
- **WHEN** `pnpm typecheck` runs
- **THEN** it exits 0 and creates no files

#### Scenario: Wrong Node major blocks install
- **WHEN** dependencies are installed under a Node.js major other than 26
- **THEN** the install exits non-zero with a message naming the required `engines` range

### Requirement: Hermetic test suite
The test suite SHALL run offline and deterministically: no network access, no
dependence on the wall clock or randomness, and no shared mutable state between
tests. HTTP behavior MUST be verified against the express app in-process; tests
MUST NOT spawn an HTTP listener.

#### Scenario: Suite runs with no network
- **WHEN** `pnpm test` runs with outbound network unavailable
- **THEN** the suite passes and exits 0

#### Scenario: Repeated runs are stable
- **WHEN** `pnpm test` runs twice in a row on unchanged sources
- **THEN** both runs pass and report the same set of executed tests

#### Scenario: No listener is opened by tests
- **WHEN** the test suite runs
- **THEN** every request is issued in-process against the express app and the test process binds no TCP port

### Requirement: Runtime configuration from the environment
Runtime configuration SHALL be read from the environment at start time. `PORT`
MUST select a TCP port and default to `3000` when unset. `NODE_ENV` MUST be
echoed for logging/behavior and default to `development` when unset. No secret
value may be committed, hardcoded, or given a usable default; the repository
SHALL ship only `.env.example` with placeholders.

#### Scenario: Default port
- **WHEN** the production artifact starts with `PORT` unset
- **THEN** it serves the health contract on TCP port 3000

#### Scenario: Configured port is honored
- **WHEN** the production artifact starts with `PORT` set to a free port
- **THEN** it serves the health contract on that port

#### Scenario: Committed example holds no secret
- **WHEN** `.env.example` is inspected
- **THEN** it contains only placeholder values for `NODE_ENV` and `PORT` and no credential or key material

### Requirement: Distroless production image
The container image SHALL be built from a multi-stage definition: dependencies
are installed and the artifact compiled in a build stage, and the final runtime
image SHALL be a distroless Node.js 26 image with no shell and no package
manager. Every base image reference MUST be pinned as tag plus sha256 digest,
and the build MUST fail when a reference lacks a digest.

#### Scenario: Distroless runtime
- **WHEN** the built image is inspected
- **THEN** its final base image is the distroless Node.js 26 runtime, the Node binary exists at `/nodejs/bin/node`, and no `sh` or package manager is present

#### Scenario: Non-root runtime
- **WHEN** the container starts
- **THEN** its default user is the distroless non-root user (uid 1000) and the running process is not uid 0

#### Scenario: Production dependencies only
- **WHEN** the image is built
- **THEN** the runtime file tree contains no development-only dependency (lint, test, or build tooling)

#### Scenario: Bare tag is rejected
- **WHEN** a `Dockerfile` `FROM` line references an image without a sha256 digest
- **THEN** the digest guard fails with a message naming the offending reference and the image is not built

### Requirement: Ordered forward-only migrations
The project SHALL ship a migrations skeleton: a directory of SQL files named
with a zero-padded numeric prefix, applied in ascending order, each applied
exactly once. Applied migrations MUST be recorded in a tracking table with its
name and current timestamp, and re-running the migration command MUST be
idempotent. No migration may alter or delete a previously applied one.

#### Scenario: Fresh database migrates
- **WHEN** the migration command runs against an empty database file
- **THEN** every migration applies in ascending order and each is recorded once in the tracking table

#### Scenario: Second run is a no-op
- **WHEN** the migration command runs a second time on the same database
- **THEN** no migration is re-applied and the command exits 0

#### Scenario: New migration applies alone
- **WHEN** a new migration file with a higher prefix is added and the command runs
- **THEN** only the new migration applies and earlier records are unchanged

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

### Requirement: Secret scan scope comes from one committed ignore file
The secret scan SHALL read its excluded paths from a single committed ignore
file at the repository root (`<entry>` per line, `#` comments and blank lines
allowed) and SHALL NOT carry exclusion patterns of its own. The same excludes
SHALL apply in the worktree scan and in the staged-content scan.

#### Scenario: Ignore file with comments parses into exclusions
- **WHEN** the ignore file contains comment lines, blank lines, and path entries
- **THEN** only the non-empty path entries become exclusions and the scan runs on the rest of the tree

#### Scenario: Staged scan uses the same excludes
- **WHEN** the secret scan runs over staged content with the ignore file present
- **THEN** it excludes the same paths as the worktree scan

### Requirement: Tooling and generated paths never reach the secret scan
Paths that no project author writes SHALL be excluded from the secret scan:
version-control internals written by the platform or the user, generated output
directories, tool caches, dependency trees, and build artifacts. A credential
placed in such a path by the environment SHALL NOT block the gate.

#### Scenario: CI clone credential does not block
- **WHEN** the secret scan runs on a checkout whose version-control configuration holds a platform-injected clone credential
- **THEN** the scan exits 0 and the report contains no finding for that path

#### Scenario: Scanner output is not rescanned
- **WHEN** the secret scan writes its report into its own output directory
- **THEN** the report is not read back as scan input and produces no findings

#### Scenario: Rule-cache fixtures are not findings
- **WHEN** a tool cache under the repository contains files whose content matches secret rules
- **THEN** the scan exits 0 without reporting them

#### Scenario: A real secret outside the excluded paths still blocks
- **WHEN** the ignore file is present and a file outside the excluded paths contains a string matching a pinned secret rule
- **THEN** the scan exits non-zero and the report names that file and rule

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

### Requirement: Node jobs share a frozen-install template
Every Node.js job SHALL pull its environment from its provider's single
shared Node setup — the GitLab hidden template (`.node` with `extends:`),
the GitHub workflow's shared install steps — which installs the pinned
pnpm, keeps the pnpm store inside the project, and runs a frozen install
against the committed lockfile, with a cache keyed on that lockfile.
Scanner jobs, shell-only guards, and Python gate jobs SHALL NOT run the
Node setup, so they never install Node dependencies.

#### Scenario: Node job installs before running
- **WHEN** a Node job (lint, build, test) runs on a clean runner
- **THEN** it installs the pinned pnpm and installs dependencies from the lockfile before its command runs

#### Scenario: Scanner and guard jobs skip the install
- **WHEN** the secret, analysis, image-guard, or Python gate jobs run
- **THEN** they do not extend `.node` and start no Node dependency install

#### Scenario: The Node setup is identical on both providers
- **WHEN** the GitLab `.node` template and the GitHub Node setup are compared
- **THEN** they install the same pinned pnpm version and run the same frozen install against the committed lockfile, and only the workflow's Node job runs them

### Requirement: Dependency-driven pipeline scheduling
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
On GitHub Actions each workflow file is its own scheduling universe — one
workflow per GitLab stage — and a workflow whose jobs consume the
vulnerability database declares the prefetch within itself.

#### Scenario: Unrelated jobs run in parallel
- **WHEN** the pipeline starts with the cheap gates, the analysis gates, and the image build chain all pending
- **THEN** every job without an unmet dependency starts immediately, and no job waits for unrelated jobs to finish first

#### Scenario: The image build starts at pipeline start
- **WHEN** the pipeline starts
- **THEN** the image build preparation job starts immediately, and the staged image exists before the analysis gates have all finished

#### Scenario: Stage order is enforced
- **WHEN** a gate fails
- **THEN** the jobs that need it do not run and the pipeline fails
- **AND** on a provider whose platform supports failure-driven cancellation (GitLab's auto-cancel) every job still running is canceled as soon as the failure happens; GitHub Actions has no platform equivalent, and the deviation is documented in the GitHub adapter's design

#### Scenario: Every job has a stage
- **WHEN** the pipeline files are parsed
- **THEN** every job declared by the GitLab adapter names one of the declared stages and no job is left in a default stage, and every job declared by a GitHub workflow belongs to the one stage that workflow mirrors

#### Scenario: The Grype prefetch precedes the supply-chain job
- **WHEN** the pipeline graph is inspected
- **THEN** the `grype-db` prefetch job is a declared need of the dependency-scan preparation and of the supply-chain matcher preparation — on GitLab through the single pipeline graph, on GitHub through the prefetch each consuming workflow declares as a need within itself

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

### Requirement: Diff-scoped baseline from the platform diff base
The secret scan and the static analysis SHALL be limited to changes since
the merge request diff base when the platform provides one; the provider
adapter SHALL inject it as `BASELINE_COMMIT` through a declared job
variable on the gates' preparation jobs, and the tool jobs' scripts SHALL
be bare wrapper calls. The tool jobs of the diff-scoped gates SHALL check
out the full history, so the platform's diff base exists in the fetched
history and the tools' own baseline handling can resolve it. When no diff
base resolves, the scans SHALL cover the full history (secrets) or the
whole tree (analysis). An empty or all-zero value SHALL be treated as no
baseline.

#### Scenario: Merge request uses the diff base
- **WHEN** the pipeline runs for a merge request
- **THEN** `BASELINE_COMMIT` equals the merge request diff base on the preparation jobs and only changes since it are reported

#### Scenario: Pipeline without a diff base scans everything
- **WHEN** the pipeline runs without a merge request diff base
- **THEN** no baseline reaches the preparations and the gates scan the full history or the whole tree, still failing on any finding

#### Scenario: All-zero commit id is never a baseline
- **WHEN** the platform would supply an all-zero commit id
- **THEN** the preparation treats it as no baseline and the gate scans everything rather than using an invalid reference

#### Scenario: The diff base is present in the tool jobs' checkout
- **WHEN** the tool jobs of the diff-scoped gates check out
- **THEN** each fetches the full history, and a pull request's baseline commit object is resolvable by the tool's own baseline handling

### Requirement: Report artifacts are published
The secret and analysis jobs SHALL publish their SARIF reports
(`reports/kingfisher.sarif`, `reports/semgrep.sarif`) as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing gate keeps its report
- **WHEN** the secrets or SAST job fails on a finding
- **THEN** the corresponding SARIF report is available as a pipeline artifact

#### Scenario: Passing gate keeps its report
- **WHEN** the secrets or SAST job passes
- **THEN** the corresponding SARIF report is available as a pipeline artifact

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

### Requirement: Gate reports are published by the pipeline

The SCA and IaC jobs SHALL publish their reports as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing dependency gate keeps its report
- **WHEN** the SCA job fails on a blocking finding
- **THEN** `reports/grype-sca.sarif` and `reports/grype-sca.json` are available as pipeline artifacts

#### Scenario: Failing configuration gate keeps its report
- **WHEN** the IaC job fails on a blocking finding
- **THEN** `reports/trivy-iac.sarif` is available as a pipeline artifact — the configuration scan runs a blocking verdict pass and a published-report pass and produces no additional report file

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

### Requirement: The workflow token is least-privilege and fork-safe
Every GitHub workflow SHALL grant its run token least privilege by defaulting
to nothing: workflow-level permissions SHALL be empty, and every job SHALL
declare its exact grant set — nothing is inherited. The committed grants map
is the single source: a job that only checks out declares `contents: read`;
a job that writes to the platform registry — the image build, the signing
driver, the promotion — declares `contents: read` plus `packages: write`; a
job that pulls the staged image — the image CBOM scan, the SBOM catalogue —
declares `contents: read` plus `packages: read`; the transient-artifact
prune declares `contents: read` plus `actions: write`; no other scope
exists. A job with no permissions block, or a grant outside the map, SHALL
fail the adapter governance gate naming the job. Workflows SHALL trigger on
push events restricted to the default branch plus pull_request events, SHALL
NOT use `pull_request_target`, and SHALL reference no repository secret —
the registry password is the per-job platform token, not a stored secret —
so a fork's pull request runs unprivileged: its read-only token fails the
registry-writing jobs closed.

#### Scenario: Read-only token everywhere
- **WHEN** the governance gate parses the committed workflow files
- **THEN** workflow-level permissions are empty, every job declares exactly the grants the committed map names for it, and the gate exits 0

#### Scenario: A job without a permissions block fails closed
- **WHEN** a workflow job declares no permissions block
- **THEN** the governance gate exits non-zero naming the job — an added job starts from a zero-scope token, never from an inherited one

#### Scenario: A grant outside the map fails closed
- **WHEN** a job declares a scope the committed map does not name for it
- **THEN** the governance gate exits non-zero naming the job and the scope

#### Scenario: No pwn-request trigger
- **WHEN** the workflow files are parsed
- **THEN** the triggers are the default-branch push filter and pull_request only, and no trigger, job, or step uses `pull_request_target`

#### Scenario: No secret is referenced
- **WHEN** the workflow files are parsed
- **THEN** no job or step references the repository secrets context; the registry password reaches the job as the per-job platform token mapped into the wrapper's environment variable

### Requirement: Contracts travel between jobs as data on GitHub
Each preparation's dotenv contract SHALL travel as a named workflow
artifact to the job that needs it, where a committed loader turns its
single-line `KEY=VALUE` data into job environment variables without
sourcing or evaluating the file. The loader SHALL fail closed on a
missing or malformed contract, and SHALL carry no gate flag, threshold,
or exit-code mapping of its own.

#### Scenario: Contract values become job variables
- **WHEN** the loader runs on a downloaded contract file
- **THEN** every `KEY=VALUE` pair becomes an environment variable visible to the job's following steps, and the file is never executed as shell code

#### Scenario: Missing contract fails closed
- **WHEN** the loader runs and no contract file exists at the expected path
- **THEN** it exits non-zero naming the missing artifact, no value is exported, and the gate's tool is never invoked

#### Scenario: Malformed line fails closed
- **WHEN** the contract file holds a line that is not single-line `KEY=VALUE` data (a value with a line break, a line without `=`)
- **THEN** the loader exits non-zero naming the offending line and exports nothing

#### Scenario: The loader holds no policy
- **WHEN** the loader is inspected
- **THEN** it names no tool flag, severity threshold, or blocking mode, and references contract values only as quoted variables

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

### Requirement: Newer runs cancel outdated ones
The workflow SHALL declare a concurrency group unique per ref with
cancel-in-progress enabled, so a newer run on the same ref cancels the
outdated in-progress run, mirroring the GitLab adapter's auto-cancel
decision.

#### Scenario: The concurrency declaration is enforced offline
- **WHEN** the workflow files are parsed
- **THEN** the workflow declares a per-ref concurrency group with `cancel-in-progress: true`, and a newer run on the same ref cancels the outdated in-progress run

### Requirement: GitHub adapter wiring is enforced by hermetic tests
A hermetic test suite SHALL parse the caller and the reusable workflow
files and enforce the adapter contract: the union of the reusable files'
jobs is job-for-job the union of the GitLab job modules (same
names, identical commands, same dependency edges to the transitive
equivalent, each job declared once), single-command gate steps, the
policy-freedom of every composite action and the in-repo path whitelist
for their references, env-image parity with the pinned file including the
invocation composites' image inputs, the empty workflow-level permission
default with every job's exact map grants, the action references confined
to the committed allowlist, the network-isolation flags of the committed
isolated set's invocations, the declared baseline variable
on the diff-scoped preparations, the prefetch needs of the database
consumers, the handoff artifacts (producers publish with the one-day
retention, consumers download by name, and no same-run cache entry
carries a handoff), the by-name evidence downloads of the
promotion, the concurrency declaration on the caller, and the digest
evidence published even on failure.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a module job missing from the union or declared twice, a job that inlines a tool flag, a bare-tag container or composite input reference, a job declaring no permissions block or a scope outside the committed map, an action reference outside the committed allowlist, an isolated-set invocation missing its network flag, a preparation missing its declared baseline variable, a database consumer missing its prefetch need, a handoff left as an artifact upload or saved under a key that omits the run identity, a promotion evidence download left out, a composite step carrying a gate flag or threshold)
- **THEN** the suite fails naming the defect

### Requirement: GitHub adapter actions are allowlisted
The GitHub workflows SHALL reference actions only from a committed allowlist
data file: the SHA-pinned platform actions (checkout, cache) and the
repository's local composite actions. Adding an action is an explicit,
reviewable change to that file. Any other reference — an external action never
listed, or a listed action referenced by something other than its pinned
commit — SHALL fail the adapter governance gate, which names the offending
file and reference. The gate has no reporting-only outcome: every failure
blocks, both in the pipeline (a check-stage job on both adapters) and in the
commit (the local gate entry chains the same validation).

#### Scenario: Allowlisted workflows pass
- **WHEN** the governance gate runs against the committed workflow files
- **THEN** every action reference is a committed allowlist entry at its pinned identity and the gate exits 0

#### Scenario: Unauthorized action fails closed
- **WHEN** a fixture workflow references an action outside the allowlist, even pinned by a full commit SHA
- **THEN** the gate exits non-zero naming the file and the reference — pinned is not authorized

#### Scenario: The local entry chains the same verdict
- **WHEN** the hooks run the governance gate locally
- **THEN** it performs the same validation against the same committed data and fails with the same messages as the pipeline job

### Requirement: One pipeline run per commit state
Each provider SHALL start at most one pipeline for a commit state. GitHub
SHALL restrict push triggers to the default branch and SHALL run
pull_request for change requests: a push to a branch with an open pull
request starts only the pull_request run. GitLab SHALL declare workflow
rules with the same effect, restricted to change requests opened within
the project: merge-request pipelines for same-project change requests,
branch pipelines only for the default branch, and an open merge request
suppresses the branch pipeline — never both for one state. A merge
request opened from a fork SHALL start no GitLab pipeline. A push to a
branch without an open change request starts no pipeline on either
provider; the feedback moves to the change request. The trigger policy
SHALL be asserted offline by the wiring suites, and the one-run-per-state
behavior is verified on the platforms' next runs.

#### Scenario: Trigger policy asserted offline
- **WHEN** the wiring suites parse the adapters
- **THEN** the GitHub caller declares its push filter to the default branch plus pull_request, the GitLab root declares the dedup workflow rules carrying the same-project restriction on the merge-request pipelines, and a sample missing either — including a merge-request rule without the same-project guard — fails the suite naming the file

#### Scenario: One run per state on the platforms
- **WHEN** a commit is pushed to a branch with an open change request
- **THEN** exactly one pipeline starts for that state — the change-request run — and it alone builds, scans, and promotes that state

#### Scenario: Merge-request pipelines carry the diff base
- **WHEN** the GitLab merge-request pipeline runs
- **THEN** the diff-scoped gates' preparations receive the merge request diff base, so their scans are limited to the changes since it

### Requirement: Shared-runner minutes are protected from fork pipelines
The pipeline SHALL protect the shared-runner budget of the monthly quota
from pipelines a fork can start. On GitLab, a merge request opened from a
fork SHALL start no pipeline (the workflow rules restrict the
merge-request pipelines to same-project change requests), and the
verification of external contributions moves to the providers where it is
free or member-gated: the trunk run on the ported `main`, and the GitHub
pull_request run. On GitHub, the fork posture is unchanged — the
pull_request run starts for forks, runs unprivileged, publishes its
analysis evidence, and fails the registry chains closed — because a
public repository's standard-runner minutes carry no quota; the operator
SHALL enable *Require approval for first-time contributors* as the
abuse guard. The asymmetry SHALL be documented on both adapter pages.

#### Scenario: A fork's GitLab merge request starts no pipeline
- **WHEN** a merge request is opened from a fork of the GitLab project
- **THEN** no pipeline starts for it, the monthly shared-runner budget is untouched, and the change request is verified only when its commits reach the trunk

#### Scenario: A fork's GitHub pull request keeps the unprivileged posture
- **WHEN** a pull request is opened from a fork on GitHub
- **THEN** the analysis cluster runs and publishes its evidence, the registry chains fail closed, and the promotion never runs

#### Scenario: The first-time-contributor guard is documented
- **WHEN** the GitHub adapter page lists the operator actions
- **THEN** *Require approval for first-time contributors* appears with its settings path, as the abuse guard the free minutes stand beside

### Requirement: Pipeline-critical paths are owner-governed
The repository SHALL commit a CODEOWNERS file at `.github/CODEOWNERS` (the
location both platforms read) assigning owners to the pipeline-critical
paths: both adapters' definitions, the provider-agnostic core, and the
guard and gate tests. The README SHALL document the operator actions that
make the ownership enforce on each platform — required owner review on
those paths (GitHub ruleset or branch protection; GitLab protected-branch
merge checks), GitLab protected runners assigned to the registry-writing
jobs, and GitLab's Token Access limited to this project. The coverage SHALL
be asserted offline: a pipeline-critical path with no owner entry fails the
check naming the path.

#### Scenario: Coverage passes offline
- **WHEN** the coverage check runs against the committed CODEOWNERS file
- **THEN** every pipeline-critical path has an owner entry and the check exits 0

#### Scenario: Uncovered critical path fails
- **WHEN** the coverage check runs against a fixture whose pipeline-critical path lacks an owner entry
- **THEN** it exits non-zero naming the path

#### Scenario: Operator actions are documented
- **WHEN** the README is inspected
- **THEN** it names the owner-review enforcement, the protected runners for the registry-writing jobs, and the Token Access restriction, each with its platform settings path

### Requirement: Local emulation images are pinned in the single source
Every image the local emulation pulls — the throwaway local registry —
SHALL be pinned as tag plus sha256 digest in the single repository image
file. The local entry SHALL read it from there; no image digest literal
MAY appear in a script, hook definition, or package script.

#### Scenario: Single source of emulation image identity
- **WHEN** the local entry is inspected
- **THEN** it references the emulation image through the pinned file's entry, and no `@sha256:` literal appears in the wrapper or `package.json`

#### Scenario: A missing emulation image entry fails closed
- **WHEN** the local entry runs and the pinned file lacks its emulation image entry
- **THEN** it exits non-zero naming the missing entry, and no emulator and no container starts

### Requirement: A local run claims structure, not platform facts
A local emulation run SHALL exercise the adapter's structure only — the
needs graph, the contract transport (dotenv artifacts consumed as data), the
unchanged committed wrappers, and fail-closed behavior. A green local run
SHALL NOT be presented as proof of the platform's measured behavior: the
runner accommodations, the file-command permissions, the cache semantics,
and the job token's real permissions are proven on real provider runs only.

#### Scenario: The fidelity boundary is documented
- **WHEN** the committed documentation describes the local emulation
- **THEN** it states what a local run proves (the graph, the contract transport, the wrappers, fail-closed) and that platform facts are proven on real runs, not locally

#### Scenario: A failing job fails the local run
- **WHEN** an emulated job's gate exits non-zero in a local run
- **THEN** the local run fails, and the jobs that need the failed job do not run

### Requirement: The local image build targets an ephemeral local registry
The local run of the image build SHALL push to a throwaway registry on a
loopback address, started and stopped by the local entry, with dummy
registry credentials composed at run time and passed only into the emulated
job environment. The committed build wrapper SHALL run unchanged, byte for
byte, and no real registry and no real credential MAY be involved.

#### Scenario: The local registry is started and stopped by the entry
- **WHEN** a local entry that includes the image build runs with a stubbed container runtime
- **THEN** it starts the pinned registry image on a loopback address, exports that address and dummy credentials as the emulated job's registry variables, and stops the container when the run ends

#### Scenario: No real credential exists locally
- **WHEN** the committed files and the composed job environment are inspected
- **THEN** the local registry credentials are dummy values composed by the wrapper at run time, appear in no committed file, and address no registry outside the loopback interface

#### Scenario: The build wrapper is unchanged
- **WHEN** the change is inspected
- **THEN** the image build wrapper is byte-for-byte identical to the one the GitLab and GitHub jobs run, and the local entry reaches it only through the emulator's scheduling of the adapter's own job

### Requirement: Local emulation entries fail closed and stay out of the hooks
Each local entry SHALL guard its prerequisites fail-closed before any
emulator runs — the container runtime reachable, the pinned emulators and
emulation images resolvable — naming what is missing. The guards SHALL be
tested hermetically, with the container runtime and the emulators stubbed,
offline and deterministically. The git hooks SHALL NOT invoke the emulators:
the pre-commit and pre-push gates keep running through the committed local
gate entry.

#### Scenario: Missing container runtime fails closed
- **WHEN** a local entry runs and the container runtime is not reachable
- **THEN** it exits non-zero naming the runtime, and no emulator and no container starts

#### Scenario: The guards are hermetic
- **WHEN** the local entries' guard tests run with outbound network unavailable
- **THEN** they pass with the container runtime and the emulators stubbed, and no test pulls an image or starts a container

#### Scenario: The hooks stay fast
- **WHEN** the hook configuration is inspected after the change
- **THEN** no hook command invokes an emulator, and the pre-commit and pre-push gates still run through the committed local gate entry unchanged

### Requirement: Transient artifacts expire at the earliest safe window
Two artifact classes exist on GitLab: transient ones (gate contracts and
the transport copies a consuming preparation re-publishes — the signing
preparation's validated-document set — plus the database prefetch's
verification contract) cross a job boundary; evidence ones (gate reports,
SBOM/CBOM/VEX documents, attestation bundles, the public key, digest
records) are the pipeline's proof. Transient artifacts SHALL expire one
hour after upload and SHALL outlive the last consumer; evidence artifacts
keep the platform default. On GitHub the same two classes exist with the
one-day floor as the transient retention: the handoffs — the gate
contracts, the CBOM transport bundle, and the database transport with its
`GRYPE_DB_OK` contract — ride run-scoped artifacts declared with
`retention-days: 1` (the platform's measured refusal of the within-run
cache), the evidence uploads keep the platform default, and the caller's
`prune-transients` job deletes the run's classified transients on a
green conclusion — on a failed run the job is skipped, so a partial
re-run still finds its producers' artifacts and the one-day retention
bounds the handoffs' residency; the separate cleanup workflow stays
deleted.

#### Scenario: The GitLab transient set carries the one-hour expiration
- **WHEN** the GitLab stage modules are inspected
- **THEN** every artifact declaration that publishes only transient files — the gate-contract preparations, the transport bundle of `supply-chain-sign-prepare`, and the prefetch's verification contract — carries an expiration of one hour

#### Scenario: GitLab evidence keeps the platform default
- **WHEN** the GitLab stage modules are inspected
- **THEN** no artifact declaration that publishes evidence files carries any expiration

#### Scenario: The transient window outlives the promotion
- **WHEN** a transient artifact's declared window is compared with the pipeline's dependency graph
- **THEN** the window exceeds the point at which the promotion — the last consumer of the digest chain — downloads its inputs, so no needs download ever meets an expired artifact

#### Scenario: GitHub transient uploads declare the one-day fallback
- **WHEN** the GitHub workflow files are inspected
- **THEN** every upload of a transient artifact — the handoffs (the gate contracts, the CBOM transport bundle, and the database transport with its verification contract) — declares the one-day platform floor, and no upload of an evidence artifact declares any retention

#### Scenario: GitHub uploads evidence only
- **WHEN** the GitHub workflow files' evidence uploads are inspected
- **THEN** every evidence upload is a classified evidence identity carrying no retention override, and the only uploads besides them are the classified transient handoffs with the one-day retention

#### Scenario: The run prunes its transients
- **WHEN** both workflow units complete successfully
- **THEN** the caller's prune-transients job deletes exactly the artifacts the committed classification calls transient — the handoffs, not the evidence — and its failure is visible on the job's step without altering the run's recorded conclusion

#### Scenario: A failed run keeps its handoffs for the re-run
- **WHEN** a run fails and a partial re-run of that run is started ("Re-run failed jobs")
- **THEN** the prune is skipped, the run's handoff artifacts remain within the one-day retention, and the re-run's consumers download them — the prune never makes a re-run unable to start

#### Scenario: Expiry changes no verdict
- **WHEN** a transient artifact expires after every declared consumer already ran
- **THEN** the pipeline's recorded result stands unchanged and no evidence artifact is affected — expiration is a storage measure, never a gate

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

### Requirement: The GitHub adapter runs one workflow per push
The repository SHALL ship exactly one GitHub workflow triggered by push
and pull_request — a caller composing reusable workflow files — so every
job of the adapter executes in a single run and each job is declared
exactly once. The reusable files SHALL be cut along the dependency graph:
one carries the jobs that consume neither the staged image digest nor the
vulnerability database, the other the jobs that consume either; every
job-level dependency edge SHALL live inside one file, and the caller SHALL
sequence only the workflow units and the promotion. The union of the
reusable files' jobs SHALL be job-for-job the union of the GitLab stage
templates — the same names, the identical commands, the same dependency
edges to the transitive equivalent — and the image chain SHALL start at
run start, so the image is staged while the analysis gates still run. The
promotion SHALL be a job of the caller: it SHALL need both workflow units,
download its complete audited evidence set by name from the same run, and
run the committed audit wrapper unchanged.

#### Scenario: One run composes the adapter
- **WHEN** the workflow files are parsed
- **THEN** exactly one workflow declares the push and pull_request triggers and calls the reusable files, and every reusable file declares only the call trigger — no stage mirror runs standalone

#### Scenario: Parity on the union
- **WHEN** the reusable files' jobs are compared with the four GitLab stage templates
- **THEN** each template job appears exactly once across the reusable files with the identical pnpm script, gate-module call, or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline

#### Scenario: Scheduling mirrors the GitLab graph
- **WHEN** the caller and the reusable files' dependency graphs are parsed
- **THEN** every job-level edge lives inside one reusable file, the image build and the vulnerability-database prefetch declare no upstream and start at run start, the supply-chain unit's jobs need the image build through in-file edges, and the caller-level promotion needs both workflow units — the image chain overlaps the analysis gates exactly as the GitLab `needs:` graph does

#### Scenario: Every producer runs once
- **WHEN** a run's jobs are inspected
- **THEN** no job body is duplicated across files: the image build, the prefetch, and each analysis-gate pair are declared once and execute once per run

#### Scenario: A fork's pull request fails the registry chains closed
- **WHEN** a fork's pull request runs the adapter
- **THEN** the read-only token fails the image build's registry authentication, the analysis cluster still runs and publishes its evidence, and the digest, signing, and promotion chains never start

### Requirement: Repeated workflow steps are shared composite actions
The adapter's repeated step patterns — the pinned-image runtime invocation,
the Node setup, the evidence publication, the by-name evidence download —
SHALL live as local composite actions under `.github/actions/`,
parameterized by inputs. Each composite SHALL hold no gate flag, severity
threshold, or exit-code mapping of its own; the workflows SHALL pass the
digest-pinned image reference to the invocation composite as an input
carrying the identical entry of the single pinned image file. A local
composite action is referenced by its in-repo path and is reviewed with
the commit that changes it — the documented exception to SHA-pinning
external actions (a repository-local file carries no external reference
to pin; the same tracking-pin class as the PyYAML apk package).

#### Scenario: The composites hold no policy
- **WHEN** a composite action's steps are inspected
- **THEN** they name no tool flag, severity threshold, blocking mode, or exit-code mapping, and every gate invocation remains the single committed command the GitLab counterpart runs

#### Scenario: The image literal stays single-source
- **WHEN** the workflows' invocation composites are inspected
- **THEN** every image input value is the identical pinned entry of `ci/tool-images.env`, the repository-owned Semgrep rule covers the composite input form, and a bare or floating input fails the scan and the wiring suite

#### Scenario: One artifact per evidence producer
- **WHEN** a job produces several evidence files, or a consumer downloads them
- **THEN** the evidence producer publishes one named artifact carrying the files, and the consumer's by-name download restores the same file layout into `reports/` — the promotion's file-based audit unchanged

### Requirement: The vulnerability-database prefetch is declared within the run
On GitHub Actions a job's dependencies SHALL be declared within its own
workflow. The run's single prefetch job SHALL live in the workflow file
whose jobs consume the vulnerability database, so the prefetch precedes
its consumers exactly as the single-pipeline graph does on GitLab. The
prefetch SHALL restore the shared 24-hour cache entry and SHALL publish
the database it produced — with the `GRYPE_DB_OK` verification contract
it writes beside the same verification — as named, run-scoped artifacts,
failing closed when it produced none. Its consuming jobs SHALL download
those artifacts by name; the preparations SHALL validate the published
verification contract, and the execution jobs SHALL consume the database.
The same-run handoff SHALL NOT ride the cache service: the platform
carries a saved cache entry only to the next run — measured twice, on the
runs of 2026-12-04 and on this change's first run — so the cache is used
only between runs and the job-to-job handoff rides artifacts.

#### Scenario: The prefetch is a declared need within the run
- **WHEN** the reusable files' dependency graphs are inspected
- **THEN** the dependency-scan preparation and the image-scan preparation each need the run's single prefetch job, and each scan job needs both its preparation and that prefetch

#### Scenario: A failed prefetch fails the run closed
- **WHEN** the run's prefetch job fails
- **THEN** the consuming preparations and scans never run and the run fails

#### Scenario: The single prefetch is transport only
- **WHEN** the prefetch job is inspected
- **THEN** it runs the identical prefetch script both providers run, holds no severity threshold or other gate policy of its own, and applies no verdict

#### Scenario: The same-run handoff is deterministic
- **WHEN** the run's prefetch job has produced a database, whatever the shared cache entry's state (never written, being written by a concurrent run, or its save failed)
- **THEN** the consuming preparations and scans read that database — the prefetch publishes it, with its verification contract, as run-scoped artifacts its consumers download by name

#### Scenario: The cache carries only the next run
- **WHEN** a job saves a cache entry and a job of the same run restores it
- **THEN** the restore misses — the platform's measured fact (the runs of 2026-12-04, and this change's first run: every same-run handoff restore missed) — so no same-run handoff is wired through the cache, and the cache carries only the cross-run shared entries (the 24-hour database window, the release tarballs, the rule set, the pnpm store)

#### Scenario: A handoff restore miss fails closed
- **WHEN** a consuming preparation finds no handoff artifact (a failed upload, a wrong name, or a producer that never ran)
- **THEN** the preparation exits non-zero naming the missing contract, and the gate's tool never runs

#### Scenario: A prefetch that produced no database publishes no handoff
- **WHEN** the prefetch's database directory holds no file at publication time
- **THEN** the prefetch job fails, writes no verification contract, and uploads no handoff artifact — the consuming gates never run on a missing database

#### Scenario: A stamp without a database is treated as missing
- **WHEN** the prefetch's cache location holds a fresh stamp and no database file (a partial restore, or a save a failed consumer job's post-step still wrote)
- **THEN** the prefetch downloads the database instead of passing the empty cache on — the stamp is not the database

#### Scenario: An update that leaves no database fails closed
- **WHEN** the update exits 0 without leaving a database file in the cache location (its 'no update available' path writes nothing)
- **THEN** the prefetch fails naming the empty cache, writes no stamp and no contract, and reports success only when the database is verifiably there

#### Scenario: A fresh shared entry still skips the download
- **WHEN** the prefetch's restore finds a shared cache entry younger than 24 hours
- **THEN** the prefetch performs no download and publishes the shared cached database as its run's handoff entry, and its consuming gates read it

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
