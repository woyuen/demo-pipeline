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
Semgrep rules digest lives only in the Semgrep rules configuration.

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
The pipeline configuration SHALL be a thin provider adapter per CI
provider — GitLab (`.gitlab-ci.yml` plus job modules under
`ci/templates/`), GitHub (workflow files under `.github/workflows/`) —
that wires jobs to the provider-agnostic scripts under `ci/` and to the
pnpm scripts and carries no scan, gate, or threshold logic of its own.
Wiring a new provider SHALL require adding that provider's adapter
files; it MAY extend the shared guards' coverage of adapter files (the
image-pinning rule's patterns, the schema check's globs, the wiring
tests) and MAY add policy-free provider-plumbing helpers under `ci/`.
It SHALL NOT change the gate modules, execution wrappers, installers, or
the pnpm command surface.

#### Scenario: YAML holds no gate logic
- **WHEN** `.gitlab-ci.yml` is inspected
- **THEN** every scanning or gating step it runs is a call to a script under `ci/` or a pnpm script, and no severity threshold, exit-code mapping, or scanner invocation is written inline in the YAML

#### Scenario: Gates are the same commands used locally
- **WHEN** the pipeline runs the lint, test, secret, or analysis gate
- **THEN** it invokes the same `pnpm` script or `ci/` script the local hooks invoke, with no provider-specific variant

#### Scenario: The second adapter reuses the same files unchanged
- **WHEN** the GitHub workflow is inspected
- **THEN** every gate step is the identical command the GitLab adapter and the local hooks run, and no `ci/` gate module, wrapper, or installer was modified or duplicated for GitHub

#### Scenario: Wiring a provider extends the guards, never the gates
- **WHEN** a change wires a new CI provider
- **THEN** the shared guards' coverage extends to that provider's adapter files, and no gate module, execution wrapper, installer, or pnpm script changes in the same change

### Requirement: Adapter schema is validated before commit
Every provider adapter SHALL be validated against its platform's schema
in the pre-commit hook: a staged file matching `*gitlab-ci*.yml` or
`ci/templates/*.yml` against the pinned `check-jsonschema` builtin
`vendor.gitlab-ci` schema, and a staged file under `.github/workflows/`
against the same pinned `check-jsonschema` builtin `vendor.github-workflows`
schema. The checks SHALL run offline and SHALL block the commit on any
schema error, naming the offending keys.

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
Every image reference the pipelines pull SHALL be an immutable
`tag@sha256` identity, in every form either adapter declares: GitLab
`image:` lines (inline and `name:` mapping) and GitHub job container or
runtime-invoked image references. The check is a repository-owned
Semgrep rule (`ci/semgrep/pipeline-images.yml`) added as a second config
to the existing SAST gate, so the hook and CI enforce it identically.
A variable reference (`$VAR` on GitLab, a workflow env reference on
GitHub) is accepted because the root `variables:` block / the
workflow-level `env:` block carries the pinned digest. A bare or
floating tag SHALL fail the gate.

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
variables block, whose values `ci/tool-images.env` pins as tag plus
sha256 digest (`SEMGREP_IMAGE`, `KINGFISHER_IMAGE`, `TRIVY_IMAGE`,
`BUILDAH_IMAGE`,
`SKOPEO_IMAGE`-less since the promotion tool became a release binary,
`PYTHON_IMAGE`). Defining the reference once avoids
drift between the workflow files and the pinned identities; the promotion
job's hosting image is the pinned `ALPINE_IMAGE`, the same base the
supply-chain jobs run their tools on.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

#### Scenario: Promotion hosting uses the supply-chain base
- **WHEN** the promotion job's image configuration is inspected in either adapter
- **THEN** it references the pinned `ALPINE_IMAGE` base — through the runtime fallback invocation chained with the installer and the wrapper — and no `SKOPEO_IMAGE` variable exists in the root variables block or the pinned image file

### Requirement: Modular pipeline includes
The pipeline SHALL be split into a root `.gitlab-ci.yml` (stages, image
variables, includes) and job modules under `ci/templates/` pulled in through
`include: local:`. Every module SHALL be schema-valid on its own and SHALL be
covered by the image-pinning rule, so a bare tag in any include fails exactly
as in the root.

#### Scenario: Root wires modules by include
- **WHEN** the root pipeline is inspected
- **THEN** it declares the stages and image variables and includes the modules under `ci/templates/`, with no job body of its own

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
requirements for their commands and images). Every tool-executing gate SHALL be
preceded by a contract-preparation job whose failure fails the pipeline and
prevents the tool job from running. Only the diff-scoped gates' preparation
jobs receive `BASELINE_COMMIT`, declared by the provider adapter; their tool
jobs receive the computed scan arguments through their contracts. A real job
SHALL fail the pipeline when its check fails.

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

### Requirement: Vulnerability database is prefetched once and cached for 18 hours

The pipeline SHALL run a database prefetch job ahead of the vulnerability
gates — one per pipeline run on GitLab, one per workflow run on GitHub, both
consuming the same cache entry — that downloads the Grype vulnerability
database and caches the result for at most 18 hours, so the database is
downloaded only when the cache entry is older than that window or missing. Both Grype gates — the dependency scan and
the supply-chain matcher — SHALL consume the prefetched cache and SHALL NOT
download a database themselves. The configuration scan is unaffected and does
not consume the vulnerability database.

#### Scenario: Fresh cache skips the download
- **WHEN** the prefetch job runs and a cache entry younger than 18 hours exists
- **THEN** it reuses the cached database and performs no download

#### Scenario: Stale or missing cache downloads
- **WHEN** the prefetch job runs with no cache entry, or an entry older than 18 hours
- **THEN** it downloads the database and refreshes the cache

#### Scenario: SCA consumes the prefetched cache
- **WHEN** the dependency scan runs after the prefetch job
- **THEN** it reads the database from the prefetched cache location and downloads nothing

#### Scenario: The matcher consumes the prefetched cache
- **WHEN** the supply-chain matcher runs after the prefetch job
- **THEN** it reads the database from the prefetched cache location and downloads nothing

#### Scenario: The per-workflow prefetch reuses the shared cache
- **WHEN** a workflow's prefetch job runs while a cache entry younger than 18 hours already exists
- **THEN** that prefetch performs no download and its consuming gates read the shared cached database

#### Scenario: Failed prefetch fails closed
- **WHEN** the prefetch job cannot produce a usable database, or a consuming gate is handed a cache location that holds none
- **THEN** the pipeline fails and the consuming gate reports the missing database instead of passing as clean

### Requirement: Gate reports are published by the pipeline

The SCA and IaC jobs SHALL publish their reports as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing dependency gate keeps its report
- **WHEN** the SCA job fails on a blocking finding
- **THEN** `reports/grype-sca.sarif` and `reports/grype-sca.json` are available as pipeline artifacts

#### Scenario: Failing configuration gate keeps its report
- **WHEN** the IaC job fails on a blocking finding
- **THEN** `reports/trivy-iac.sarif` and `reports/trivy-iac.json` are available as pipeline artifacts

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
when the supply-chain step passed. The promotion job SHALL audit the
complete evidence set in the same job — before the copy — and SHALL copy
the staged manifest **by digest** to the commit tag in a single
registry-to-registry transfer performed by the release-pinned regctl binary
(installed at job start from `ci/install-regctl.sh`, the version and the
committed asset digest pinned in `ci/tool-versions.list`), publishing the
same manifest, and SHALL fail closed, naming both digests, when the digest
the registry retains for the promoted tag differs from the staged digest.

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
- **THEN** regctl comes from `ci/install-regctl.sh` at the version and the committed asset digest pinned in `ci/tool-versions.list`, the cached release asset is verified against that committed digest before installation, and no skopeo image pin exists anywhere in the repository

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

### Requirement: The GitHub check workflow mirrors the GitLab check stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's check stage: one job per check-stage job (`lint`,
`secrets-prepare`, `secrets`, `check-digests`, `grype-db`, `iac-prepare`,
`iac`), each running the identical command its GitLab counterpart runs,
scheduled by the same dependency edges, with its SARIF evidence published
even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab check-stage template
- **THEN** every job's command is the identical pnpm script, gate-module call through the pinned interpreter, or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** each gate job needs exactly its preparation job and no other, and every job without an upstream dependency starts at run start, exactly as the GitLab `needs:` graph declares

#### Scenario: A failed preparation prevents its tool job
- **WHEN** a preparation job (`secrets-prepare`, `iac-prepare`) exits non-zero
- **THEN** the gate job that needs it never runs and the workflow run fails

#### Scenario: A blocking verdict fails the run
- **WHEN** the IaC gate's verdict pass exits 1 (a CRITICAL/HIGH configuration finding no ignore-file entry covers)
- **THEN** the `iac` job fails, the workflow run fails, and `reports/trivy-iac.sarif` is still published as an artifact

#### Scenario: A record-mode finding reports without failing
- **WHEN** the secrets gate exits its findings code in its record mode with a written report
- **THEN** the `secrets` job passes and `reports/kingfisher.sarif` is published as an artifact, while a Kingfisher scan error, or a findings exit with no report, fails the job

### Requirement: The GitHub build workflow mirrors the GitLab build stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's build stage: one job per build-stage job (`build`, `test`,
`gate-logic`, `sast-prepare`, `sast`, `sca-prepare`, `sca`), each running the
identical command its GitLab counterpart runs, scheduled by the same
dependency edges, with its evidence published even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab build-stage template
- **THEN** every job's command is the identical pnpm script, gate-module call through the pinned interpreter, or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** each gate job needs exactly its preparation job and no other, the dependency-scan preparation additionally needs the workflow's own prefetch job, and every job without an upstream dependency starts at run start, exactly as the GitLab `needs:` graph declares

#### Scenario: A failed preparation prevents its tool job
- **WHEN** a preparation job (`sast-prepare`, `sca-prepare`) exits non-zero
- **THEN** the gate job that needs it never runs and the workflow run fails

#### Scenario: A blocking SAST verdict fails the run
- **WHEN** the SAST pass exits 1 (a finding the committed blocking configuration flags)
- **THEN** the `sast` job fails, the workflow run fails, and `reports/semgrep.sarif` is still published as an artifact

#### Scenario: A clean SAST pass reports without failing
- **WHEN** the SAST pass exits 0 (no finding within the diff-scoped baseline)
- **THEN** the `sast` job passes and `reports/semgrep.sarif` is published as an artifact, while a Semgrep error (exit 2 or above) fails the job

#### Scenario: A blocking SCA verdict fails the run
- **WHEN** the SCA pass exits 2 (a CRITICAL/HIGH dependency finding no committed VEX statement justifies)
- **THEN** the `sca` job fails, the workflow run fails, and `reports/grype-sca.json` and `reports/grype-sca.sarif` are still published as artifacts

#### Scenario: A non-blocking SCA verdict reports without failing
- **WHEN** the SCA pass exits 0 with findings below the blocking severity (MEDIUM/LOW)
- **THEN** the `sca` job passes and both reports are published as artifacts, while a scan error, or a blocking exit with no report written, fails the job

### Requirement: The GitHub package workflow mirrors the GitLab package stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's package stage: one job per package-stage job (`docker-build`),
running the identical committed build wrapper its GitLab counterpart runs,
with no upstream dependency so it starts at run start. The staging push
SHALL target the platform's own registry with the per-job workflow token
mapped into the build wrapper's registry variables; the digest evidence
SHALL be published as named artifacts even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab package-stage template
- **THEN** the one job's command is the identical committed `ci/` wrapper, and no tool flag, threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** `docker-build` declares no upstream dependency and starts at run start, exactly as the GitLab `needs: []` declares, and the workflow's concurrency declaration mirrors the other workflows'

#### Scenario: The staging push uses the per-job platform token
- **WHEN** the docker-build job's environment is inspected
- **THEN** the registry variables are mapped to the platform registry — the registry address, the literal lowercase image path of this repository, the actor as the user, and the per-job workflow token as the password — and no repository secret is referenced anywhere

#### Scenario: A fork's pull request fails the push closed
- **WHEN** a fork's pull request runs the docker-build job
- **THEN** the read-only token makes the registry authentication fail, the job fails closed, and no digest artifact is published as evidence of success

#### Scenario: The digest evidence is published even on failure
- **WHEN** the docker-build job fails after the registry retained a digest
- **THEN** `reports/image-digest.txt` and `reports/image.env` are still published as named artifacts, and a consumer loads their single-line `KEY=VALUE` data through the committed loader without sourcing it

### Requirement: The vulnerability-database prefetch is declared per workflow
On GitHub Actions a job's dependencies SHALL be declared within its own
workflow. Every workflow whose jobs consume the vulnerability database SHALL
declare the database prefetch as a need within that workflow, so the prefetch
precedes the consuming preparations exactly as the single-pipeline graph does
on GitLab. The prefetch SHALL restore the shared cache entry and SHALL
publish the database it produced as a named, run-scoped artifact — failing
closed when it produced none — and its consuming jobs SHALL download that
artifact by name. The same-run handoff SHALL NOT depend on the platform's
best-effort cache: a reservation race between two workflows' prefetch jobs, a
save skipped for an existing entry outside the run's restore scope, or a
failed save SHALL NOT leave the consuming gates without the database the same
run's prefetch produced.

#### Scenario: The prefetch is a declared need within the workflow
- **WHEN** the build workflow's dependency graph is inspected
- **THEN** the dependency-scan preparation needs the workflow's own prefetch job, and the scan job needs both that prefetch and its preparation

#### Scenario: A failed prefetch fails the workflow closed
- **WHEN** the workflow's prefetch job fails
- **THEN** the dependency-scan preparation and the scan job never run and the workflow run fails

#### Scenario: The twin prefetch is transport only
- **WHEN** the workflow's prefetch job is inspected
- **THEN** it runs the identical prefetch script the check workflow's job runs, holds no severity threshold or other gate policy of its own, and applies no verdict

#### Scenario: The same-run handoff is deterministic
- **WHEN** the workflow's prefetch job has produced a database, whatever the shared cache entry's state (never written, being written by the other workflow's prefetch, existing outside the run's restore scope, or its save failed)
- **THEN** the consuming preparations and the scan read that database — the prefetch publishes it as a run-scoped artifact the consumers download by name

#### Scenario: A prefetch that produced no database fails closed
- **WHEN** the prefetch's database directory holds no file at publication time
- **THEN** the artifact upload fails the prefetch job, and the consuming gates never run on a missing database

#### Scenario: A stamp without a database is treated as missing
- **WHEN** the prefetch's cache location holds a fresh stamp and no database file (a partial restore, or a save a failed consumer job's post-step still wrote)
- **THEN** the prefetch downloads the database instead of passing the empty cache on — the stamp is not the database

#### Scenario: An update that leaves no database fails closed
- **WHEN** the update exits 0 without leaving a database file in the cache location (its 'no update available' path writes nothing)
- **THEN** the prefetch fails naming the empty cache, writes no stamp, and reports success only when the database is verifiably there

#### Scenario: A fresh shared entry still skips the download
- **WHEN** the prefetch's restore finds a shared cache entry younger than 18 hours
- **THEN** the prefetch performs no download and publishes the shared cached database as its artifact, and its consuming gates read it

### Requirement: The GitHub secure workflow mirrors the GitLab secure stage
The repository SHALL ship a GitHub Actions workflow mirroring the GitLab
adapter's secure stage: one job per secure-stage job (`cbom-repo`,
`cbom-image`, `cbom-merge-prepare`, `cbom-merge`, `supply-chain-sbom`,
`supply-chain-vex-prepare`, `supply-chain-vex`, `supply-chain-sign-prepare`,
`supply-chain-sign`, `docker-promote`), each running the identical committed
command its GitLab counterpart runs, scheduled by the same dependency edges,
with its evidence published even on failure.

#### Scenario: Job-for-job command parity
- **WHEN** the workflow is compared job by job with the GitLab secure-stage template
- **THEN** every job's command is the identical gate-module call through the pinned interpreter or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline in the workflow

#### Scenario: Scheduling mirrors the needs graph
- **WHEN** the workflow files are parsed
- **THEN** each secure-stage job needs exactly the jobs its GitLab counterpart needs — the image CBOM scan and the SBOM catalogue need the image build, the CBOM merge preparation needs both CBOM passes, the VEX and signing chains need their predecessors, and the promotion needs the image build, the SBOM, the VEX, and the signing jobs — and every job without an upstream dependency starts at run start, exactly as the GitLab `needs:` graph declares

#### Scenario: The registry mapping uses the per-job platform token
- **WHEN** the registry-authenticated jobs' environments are inspected
- **THEN** the registry variables are mapped to the platform registry — the registry address, the literal lowercase image path of this repository, the actor as the user, and the per-job workflow token as the password — and no repository secret is referenced anywhere

#### Scenario: A blocking image-scan verdict fails the run
- **WHEN** the image-scan matcher exits its blocking code (a CRITICAL/HIGH finding in the staged image no committed VEX statement justifies)
- **THEN** the matcher job fails, the workflow run fails, and its vulnerability reports and the applied OpenVEX are still published as named artifacts

#### Scenario: A non-blocking image-scan verdict reports without failing
- **WHEN** the image-scan matcher exits 0 with findings below the blocking severity (MEDIUM/LOW)
- **THEN** the matcher job passes and its reports are published as named artifacts, while a scan error, or a blocking exit with no report written, fails the job

#### Scenario: The promotion audits the complete in-run evidence set
- **WHEN** the promotion job runs
- **THEN** every report its committed wrapper audits — the four analysis SARIFs, the SBOM in SPDX and CycloneDX plus the native catalogue, the matched vulnerability reports and the applied OpenVEX, the merged CBOM, the public signing key, the four attestation bundles, and the recorded image digest — is present and non-empty in `reports/`, downloaded by name from this run's jobs, and a missing or empty report fails the promotion before the registry is contacted

#### Scenario: The published reference names the scanned digest
- **WHEN** the promotion succeeds
- **THEN** the immutable commit-SHA tag names exactly the digest the run recorded and every scan consumed, and the registry-retained digest of the published tag is recorded as evidence — a mismatch at either end fails the promotion closed

#### Scenario: Evidence is published even on failure
- **WHEN** any secure-stage job fails after producing a document
- **THEN** that document is still published as a named artifact of the run

#### Scenario: A fork's pull request fails the promotion closed
- **WHEN** a fork's pull request runs the secure workflow
- **THEN** the read-only token fails the image-build twin's registry authentication, the analysis twins still run and publish their evidence, the digest and signing chains never start, and the promotion never runs

### Requirement: The secure workflow redeclares its cross-stage producers in-run
The secure workflow SHALL declare its own twins of every cross-stage producer
its promotion audits: the image build (staging push and digest recording),
the vulnerability-database prefetch, and the four analysis-gate pairs. Each
twin SHALL run the identical command its standalone-workflow counterpart
runs, and no job of the secure workflow SHALL consume an artifact of another
workflow run.

#### Scenario: The in-run producer set is complete
- **WHEN** the secure workflow's job set is parsed
- **THEN** it declares the image build, the database prefetch, and the four analysis-gate pairs (preparation and execution each), alongside the ten secure-stage jobs, and no other extra job

#### Scenario: The twins hold no policy of their own
- **WHEN** a twin job is inspected
- **THEN** its command is the identical pnpm script, gate-module call, or committed `ci/` wrapper its standalone-workflow counterpart runs, it carries the same dependency edges as its standalone counterpart, and it declares no threshold, flag, or verdict of its own

#### Scenario: The promotion needs exactly its audited producers
- **WHEN** the secure workflow's dependency graph is inspected
- **THEN** the promotion needs the image build, the four analysis twins, and the secure-stage jobs its GitLab counterpart needs, so a failed producer prevents the promotion from running

#### Scenario: The digest travels by name from the twin
- **WHEN** the image-consuming jobs (the image CBOM scan, the SBOM catalogue, the image-scan preparation, the signing preparation, the promotion) run
- **THEN** they load the recorded digest from the image-build twin's named artifacts through the committed loader as data, never a staging tag and never an artifact of another run

#### Scenario: The database travels by name from the twin
- **WHEN** the image-scan preparation and matcher run
- **THEN** they read the vulnerability database from the prefetch twin's named, run-scoped artifact, and the prefetch is a declared need of both

### Requirement: The workflow token is least-privilege and fork-safe
Every GitHub workflow SHALL grant its run token least privilege:
workflow-level `contents: read` and no other scope at workflow level. The
exceptions SHALL be job-scoped only: a job that writes to the platform
registry — the image build, the signing driver, the promotion — MAY grant
itself `packages: write` at job level, a job that pulls the staged image from
it — the image CBOM scan, the SBOM catalogue — MAY grant itself `packages:
read` at job level, and no other job SHALL declare any permission of its
own. Workflows SHALL trigger only on push and pull_request events, SHALL NOT
use `pull_request_target`, and SHALL reference no repository secret — the
registry password is the per-job platform token, not a stored secret — so a
fork's pull request runs unprivileged: its read-only token fails the
registry-writing jobs closed.

#### Scenario: Read-only token everywhere
- **WHEN** the workflow files are parsed
- **THEN** workflow-level permissions are exactly `contents: read`, every job outside the registry-writing and image-pulling exceptions declares no permission of its own, each registry-writing job declares exactly `contents: read` plus `packages: write` at job level, and each image-pulling job declares exactly `contents: read` plus `packages: read` at job level

#### Scenario: No pwn-request trigger
- **WHEN** the workflow files are parsed
- **THEN** the triggers are push and pull_request only, and no trigger, job, or step uses `pull_request_target`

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
Every workflow job SHALL run its gates inside the same digest-pinned
image its GitLab counterpart uses, declared as the literal identical
entry of `ci/tool-images.env` — for the container-hosted jobs (the
platform rejects the `env` context in `container.image`) and for the
images invoked through the container runtime alike. The wiring suite
SHALL enforce the parity entry-for-entry.
Where GitHub's runner cannot host that image as a job container (a musl
base or a shell the runner cannot drive), the job SHALL execute the same
image through the container runtime on the runner, with the committed
scripts running inside it unchanged.

#### Scenario: Single source of image identity
- **WHEN** the workflow's image declarations are compared with `ci/tool-images.env`
- **THEN** every image reference — each job container and each runtime invocation — is the identical pinned entry of the variable its job maps to, and the workflow declares no workflow-level image `env` block

#### Scenario: Gates execute inside the pinned image
- **WHEN** a job whose pinned image cannot host the runner's job shell runs
- **THEN** the job runs on the GitHub-hosted runner, invokes the same pinned env reference through the container runtime, and the committed scripts execute inside that container — no gate ever runs outside a pinned image

#### Scenario: Pinned images pass
- **WHEN** every workflow job's image reference is the literal pinned entry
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
A hermetic test suite SHALL parse the workflow files and enforce the
adapter contract: job-for-job parity with the GitLab template each workflow
mirrors (the check template for the check workflow, the build template for
the build workflow, the package template for the package workflow, the
secure template for the secure workflow), single-command gate steps,
env-image parity with the pinned file, least-privilege permissions including
the job-scoped registry writes and the image-pulling jobs' scoped read, the
declared baseline variable on the diff-scoped preparation, the prefetch
needs of the database consumers, the in-run redeclaration of every
cross-stage producer the secure workflow's promotion audits, the by-name
evidence downloads of the promotion, the concurrency declaration, and the
digest evidence published even on failure.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a job that inlines a tool flag, a bare-tag container reference, a permission outside the job-scoped registry exceptions, a preparation missing its declared baseline variable, a database consumer missing its prefetch need, a digest artifact missing its always-publish step, a missing cross-stage producer twin, a promotion evidence download left out)
- **THEN** the suite fails naming the defect

### Requirement: The adapters run locally through pinned emulators
The repository SHALL provide committed local entries that run each provider
adapter's own pipeline files with a pinned emulator — `gitlab-ci-local` for
GitLab, `act` for GitHub — invoked through pnpm scripts with optional
job-name selection. Each entry SHALL be a thin policy-free wrapper under
`ci/` that composes the invocation and holds no gate flag, threshold, or
exit-code mapping of its own; no adapter file, gate module, execution
wrapper, or installer MAY change for the emulation.

#### Scenario: The local entry runs the repository's own adapter
- **WHEN** a local entry is inspected or run
- **THEN** it points the pinned emulator at the committed adapter files unchanged (`.gitlab-ci.yml` with its includes, `.github/workflows/*.yml`), and every emulated job runs the identical committed command its provider counterpart runs

#### Scenario: Job selection is passed through
- **WHEN** the local entry runs with job names as arguments, against a stubbed emulator
- **THEN** the emulator receives exactly those job names; with no argument it receives none, meaning every job

#### Scenario: The emulators are pinned like the local tooling
- **WHEN** the local tool pins are inspected
- **THEN** both emulators are pinned through the local tool manager with checksum-verified backend versions, and an unpinned or floating emulator reference fails the guard tests

### Requirement: Local emulation images are pinned in the single source
Every image the local emulation pulls — the emulator's runner-image mapping
and the throwaway local registry — SHALL be pinned as tag plus sha256 digest
in the single repository image file. The local entries SHALL read them from
there; no image digest literal MAY appear in a script, hook definition, or
package script.

#### Scenario: Single source of emulation image identity
- **WHEN** the local entries are inspected
- **THEN** they reference the emulation images through the pinned file's entries, and no `@sha256:` literal appears in the wrappers or `package.json`

#### Scenario: A missing emulation image entry fails closed
- **WHEN** a local entry runs and the pinned file lacks its emulation image entry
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
Two artifact classes exist: transient ones (gate contracts, transport copies
re-published by a consuming preparation, the GitHub database artifact) cross
a job boundary; evidence ones (gate reports, SBOM/CBOM/VEX documents,
attestation bundles, the public key, digest records) are the run's proof.
Transient artifacts SHALL expire one hour after upload on GitLab, SHALL
declare one-day retention on GitHub, and SHALL outlive the last consumer;
evidence artifacts keep the platform default.

#### Scenario: The GitLab transient set carries the one-hour expiration
- **WHEN** the GitLab stage modules are inspected
- **THEN** every artifact declaration that publishes only transient files — the four gate-contract preparations, the two transport bundles (`cbom-merge-prepare`, `supply-chain-sign-prepare`), and the VEX preparation contract — carries an expiration of one hour

#### Scenario: GitLab evidence keeps the platform default
- **WHEN** the GitLab stage modules are inspected
- **THEN** no artifact declaration that publishes evidence files carries any expiration

#### Scenario: The transient window outlives the promotion
- **WHEN** a transient artifact's declared window is compared with the pipeline's dependency graph
- **THEN** the window exceeds the point at which the promotion — the last consumer of the digest chain — downloads its inputs, so no `needs` download ever meets an expired artifact

#### Scenario: GitHub transient uploads declare the one-day fallback
- **WHEN** the GitHub stage workflows are inspected
- **THEN** every upload of a transient artifact declares a retention of one day, and no upload of an evidence artifact declares any retention

#### Scenario: Expiry changes no verdict
- **WHEN** a transient artifact expires after every declared consumer already ran
- **THEN** the run's recorded result stands unchanged and no evidence artifact is affected — expiration is a storage measure, never a gate

### Requirement: A cleanup run prunes exactly the transient artifacts of a completed GitHub run
GitHub has no sub-day retention, so a cleanup workflow SHALL run when any
stage workflow completes, whatever its conclusion, and SHALL delete exactly
the transient artifact names of that completed run — no other name and no
other run. Its failure SHALL be visible as its own failed run and SHALL NOT
alter the triggering run's recorded conclusion.

#### Scenario: Cleanup runs on success and failure
- **WHEN** a stage workflow completes, with either a success or a failure conclusion
- **THEN** the cleanup deletes that run's transient artifacts, and the run's evidence artifacts remain downloadable

#### Scenario: A failing gate keeps its evidence
- **WHEN** a gate fails and its reports are published, and the cleanup then runs
- **THEN** the failing gate's reports remain downloadable after the cleanup — only the transient names are deleted

#### Scenario: The cleanup deletes no other run
- **WHEN** the cleanup runs for a completed run
- **THEN** it addresses only that run's artifacts and no artifact of any other run

#### Scenario: A failed cleanup changes no verdict
- **WHEN** the cleanup itself fails
- **THEN** the triggering run's recorded conclusion stands unchanged and the cleanup's failure is visible as its own failed run

#### Scenario: The cleanup holds least privilege
- **WHEN** the cleanup workflow is inspected
- **THEN** it triggers on the four stage workflows' completion, grants itself only the artifact-management write permission at job level, and pins every action it uses by immutable reference

### Requirement: The artifact classification is one committed source
The transient/evidence classification SHALL live in one committed data file
under `ci/`, naming every transient artifact on both providers. It SHALL be
the cleanup's only deletion list, and the hermetic wiring suites of both
adapters SHALL assert that every artifact declaration in the GitLab stage
modules and every named upload in the GitHub workflows is classified and
matches it.

#### Scenario: Both adapters conform offline
- **WHEN** the wiring suites run offline against the committed pipeline definitions
- **THEN** every transient declaration carries its window, every evidence declaration carries none, and both match the committed classification

#### Scenario: An unclassified artifact fails the suites
- **WHEN** a stage module gains an artifact declaration with no classification entry
- **THEN** the wiring suites fail naming the unclassified declaration

#### Scenario: The conformance check is verified against a bad sample
- **WHEN** the wiring suites run against a deliberately misclassified sample (an evidence artifact marked transient, a transient declaration missing its window)
- **THEN** they fail naming the sample
