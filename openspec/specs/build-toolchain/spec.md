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
`pnpm typecheck`, the secret scan over the exact staged content
(`ci/secrets.sh --staged`), and the static application security analysis over
the staged files (`ci/sast.sh {staged_files}`). The commit MUST abort when any
check fails.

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
since the baseline commit (`ci/secrets.sh` with `BASELINE_COMMIT`), and the
static application security analysis likewise (`ci/sast.sh`). The baseline is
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
- **WHEN** `ci/tool-images.env` contains a reference without `@sha256:` (validated by `ci/check-digests.sh`), or the Semgrep rules configuration carries a malformed digest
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
`ci/tool-images.env`. No image digest literal may appear in a script, hook
definition or package script; the Semgrep rules digest lives only in the
Semgrep rules configuration.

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

### Requirement: Scanner reports
The secret scan SHALL write `reports/kingfisher.sarif`, the static analysis
`reports/semgrep.sarif`, the dependency scan `reports/trivy-sca.sarif` and the
configuration scan `reports/trivy-iac.sarif`, each in every mode. Semgrep and
the secret scan keep their own block-by-default policy; Trivy reports block
only under the threshold policy defined by their own requirements. A scan error
MUST block in every mode. All reports MUST be ignored by version control.

#### Scenario: Secret report written
- **WHEN** the secret scan runs on a clean tree
- **THEN** it exits 0 and `reports/kingfisher.sarif` exists with no findings

#### Scenario: Analysis finding blocks
- **WHEN** a source file contains a static-analysis finding from the rule set
- **THEN** the analysis exits non-zero and the finding is present in `reports/semgrep.sarif`

#### Scenario: Observe-only mode reports without blocking
- **WHEN** `SAST_BLOCKING=false` or `SECRETS_BLOCKING=false` is set and findings exist
- **THEN** the gate exits 0 and the findings remain in the SARIF report

#### Scenario: Trivy findings block at or above the threshold
- **WHEN** the dependency or configuration scan reports a CRITICAL or HIGH finding that no VEX statement justifies
- **THEN** the corresponding gate exits non-zero and the finding is present in its SARIF report

#### Scenario: Trivy findings below the threshold report without blocking
- **WHEN** the dependency or configuration scan reports only MEDIUM and LOW findings
- **THEN** the corresponding gate exits 0 and the findings remain in its SARIF report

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
The secret scan SHALL fail with a non-zero exit and a message naming the ignore
file when the file is absent, instead of scanning the checkout unfiltered.

#### Scenario: Absent ignore file blocks the gate
- **WHEN** the secret scan runs and the ignore file does not exist
- **THEN** it exits non-zero, names the missing file, and writes no clean verdict

#### Scenario: Empty ignore file blocks the gate
- **WHEN** the ignore file contains only comments and blank lines
- **THEN** it exits non-zero and names the file rather than passing with no excludes

### Requirement: Provider adapter boundary
The pipeline configuration SHALL be a thin provider adapter: a single
`.gitlab-ci.yml` that declares stages, wires jobs to the provider-agnostic
scripts under `ci/` and to the pnpm scripts, and carries no scan, gate, or
threshold logic of its own. Wiring a second provider SHALL require adding or
replacing the adapter file only, with no change to the `ci/` scripts or the
pnpm command surface.

#### Scenario: YAML holds no gate logic
- **WHEN** `.gitlab-ci.yml` is inspected
- **THEN** every scanning or gating step it runs is a call to a script under `ci/` or a pnpm script, and no severity threshold, exit-code mapping, or scanner invocation is written inline in the YAML

#### Scenario: Gates are the same commands used locally
- **WHEN** the pipeline runs the lint, test, secret, or analysis gate
- **THEN** it invokes the same `pnpm` script or `ci/` script the local hooks invoke, with no provider-specific variant

### Requirement: Adapter schema is validated before commit
The GitLab CI adapter SHALL be validated against the GitLab CI schema in the
pre-commit hook whenever a file matching `*gitlab-ci*.yml` is staged. The
check SHALL use the pinned `check-jsonschema` builtin `vendor.gitlab-ci`
schema, SHALL run offline, and SHALL block the commit on any schema error,
naming the offending keys.

#### Scenario: Valid adapter commits
- **WHEN** a staged `*gitlab-ci*.yml` file conforms to the GitLab CI schema
- **THEN** the check exits 0 and the commit proceeds

#### Scenario: Invalid adapter blocks the commit
- **WHEN** a staged `*gitlab-ci*.yml` file has an unknown top-level job key or a malformed job field
- **THEN** the check exits non-zero, names the offending keys, and the commit aborts

#### Scenario: Non-matching files skip the check
- **WHEN** only files that do not match `*gitlab-ci*.yml` are staged
- **THEN** the schema check does not run

### Requirement: Adapter images are digest-checked
Every `image:` in the pipeline and its includes SHALL be an immutable
`tag@sha256` identity, in both the inline (`image: value`) and mapping
(`image: {name: value}`) forms. The check is a repository-owned Semgrep rule
(`ci/semgrep/pipeline-images.yml`) added as a second config to the existing
SAST gate, so the hook and CI enforce it identically. A variable reference
(`$VAR`) is accepted, because the root `variables:` block carries the pinned
digest. A bare or floating tag SHALL fail the gate.

#### Scenario: Bare pipeline image is rejected
- **WHEN** the pipeline or an include declares an `image:` (inline or `name:` form) with a bare or floating tag
- **THEN** the SAST gate exits non-zero and the finding names `gitlab-ci-image-tag-digest`

#### Scenario: Pinned or variable images pass
- **WHEN** every `image:` is `tag@sha256` or references a variable
- **THEN** the rule reports no finding and the gate exits 0

#### Scenario: A job key is not an image line
- **WHEN** a job whose name contains `image` (for example `image-build:`) has no `image:` key
- **THEN** the rule reports no finding

### Requirement: Images referenced through variables
Every `image:` the pipeline pulls SHALL come from a variable defined once in
the root `variables:` block, whose value is the digest-pinned reference in
`ci/tool-images.env` (`NODE_IMAGE`, `SEMGREP_IMAGE`, `KINGFISHER_IMAGE`).
Defining the reference once avoids repeating the digest across job modules.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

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
Every Node.js job SHALL pull its environment from a single hidden template
(`.node`) with `extends:`, which installs the pinned pnpm, keeps the pnpm
store inside the project, and runs a frozen install against the committed
lockfile, with a cache keyed on that lockfile. Scanner jobs and shell-only
guards SHALL NOT extend the template, so they never install Node
dependencies.

#### Scenario: Node job installs before running
- **WHEN** a Node job (lint, build, test) runs on a clean runner
- **THEN** it installs the pinned pnpm and installs dependencies from the lockfile before its command runs

#### Scenario: Scanner and guard jobs skip the install
- **WHEN** the secret, analysis, or image-guard jobs run
- **THEN** they do not extend `.node` and start no Node dependency install

### Requirement: Ordered pipeline stages
The pipeline SHALL declare four ordered stages — a checks stage (lint,
secrets, IaC scan), a build-and-test stage (build, test, SAST, SCA), an image
stage (image build), and a security stage (container scan, DAST,
supply-chain) — and each job SHALL belong to exactly one of them. A job in a
later stage SHALL NOT start until every earlier-stage job it depends on has
succeeded.

#### Scenario: Stage order is enforced
- **WHEN** a job in an earlier stage fails
- **THEN** jobs in later stages do not run and the pipeline fails

#### Scenario: Every job has a stage
- **WHEN** `.gitlab-ci.yml` is parsed
- **THEN** every declared job names one of the four stages and no job is left in a default stage

### Requirement: Implemented gate jobs
The pipeline SHALL run, as real jobs, only gates whose tooling exists: lint, the
secret scan, build, tests, static analysis, dependency scan, configuration scan,
and the vulnerability-database prefetch preceding the dependency scan (see the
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

#### Scenario: Database prefetch applies no gate
- **WHEN** the vulnerability-database prefetch is inspected
- **THEN** it only makes the database available and applies no severity threshold of its own

### Requirement: Diff-scoped baseline in the pipeline
The secret scan and the static analysis SHALL be limited to changes since a
baseline commit resolved by `ci/baseline-commit.sh` and injected as
`BASELINE_COMMIT`; when no baseline resolves the scan SHALL cover the full
history (secrets) or the whole tree (analysis). The pipeline SHALL NOT inject
an all-zero commit id as a baseline.

#### Scenario: Merge request uses the diff base
- **WHEN** the pipeline runs for a merge request
- **THEN** `BASELINE_COMMIT` equals the merge request diff base and only changes since it are reported

#### Scenario: Trunk checkout uses the merge base
- **WHEN** the pipeline runs on any checkout without a merge request diff base
- **THEN** `BASELINE_COMMIT` is the trunk merge-base and only changes since it are reported

#### Scenario: Unresolvable baseline scans everything
- **WHEN** no baseline resolves (shallow checkout with no usable trunk ref)
- **THEN** no `BASELINE_COMMIT` is injected and the gates scan the full history or whole tree, still failing on any finding

#### Scenario: All-zero commit id is never a baseline
- **WHEN** the platform would supply an all-zero commit id
- **THEN** no `BASELINE_COMMIT` is injected and the gate scans everything rather than using an invalid reference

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
`reports/trivy-sca.sarif` in every mode. A CRITICAL or HIGH vulnerability that
no VEX statement justifies SHALL block the pipeline; MEDIUM and LOW
vulnerabilities SHALL be reported in the SARIF report without blocking. A scan
that could not run to completion SHALL block in every mode, and a blocking run
that leaves no report SHALL also block.

#### Scenario: Clean dependency graph passes
- **WHEN** the dependency scan finds no CRITICAL or HIGH vulnerability
- **THEN** it exits 0 and `reports/trivy-sca.sarif` exists with no blocking finding

#### Scenario: High severity blocks
- **WHEN** the lockfile resolves a dependency with a HIGH vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and `reports/trivy-sca.sarif` names that vulnerability

#### Scenario: Critical severity blocks
- **WHEN** the lockfile resolves a dependency with a CRITICAL vulnerability that no VEX statement justifies
- **THEN** the gate exits non-zero and `reports/trivy-sca.sarif` names that vulnerability

#### Scenario: Medium and low report without blocking
- **WHEN** the dependency scan finds only MEDIUM and LOW vulnerabilities
- **THEN** the gate exits 0 and those findings remain in `reports/trivy-sca.sarif`

#### Scenario: VEX-justified finding does not block
- **WHEN** a CRITICAL or HIGH finding is covered by a VEX statement that marks it not affected
- **THEN** the gate exits 0 and the finding is no longer reported as a blocking result

#### Scenario: Scan error blocks
- **WHEN** the dependency scan cannot complete (its vulnerability database is missing or unreadable, or the scanner returns an error)
- **THEN** the gate exits non-zero in every mode instead of reporting a clean verdict

#### Scenario: Missing report blocks a blocking run
- **WHEN** the dependency scan exits with a blocking outcome but `reports/trivy-sca.sarif` was not written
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
Both Trivy gates SHALL read their exclusion list from a single committed ignore
file at the repository root (the `trivyignore` file, one entry per line, `#`
comments and blank lines allowed) and SHALL pass it explicitly to every scan; a
missing or unreadable ignore file SHALL fail the gate instead of scanning
unfiltered. The gates SHALL carry no ignore pattern of their own.

#### Scenario: Ignored finding does not block
- **WHEN** a CRITICAL or HIGH finding matches an entry in the ignore file
- **THEN** the gate exits 0 and the ignored finding is not reported as a blocking result

#### Scenario: Ignore file is passed to every scan
- **WHEN** either gate invokes the scanner, in the verdict pass or the report pass
- **THEN** the scan is given the committed ignore file at the repository root

#### Scenario: Missing ignore file fails closed
- **WHEN** the ignore file does not exist or is unreadable
- **THEN** the gate exits non-zero with a message naming the missing ignore file instead of scanning unfiltered

#### Scenario: An entry outside the ignore list still blocks
- **WHEN** the ignore file exists and a CRITICAL finding matches no entry in it
- **THEN** the gate exits non-zero

### Requirement: Vulnerability database is prefetched once and cached for 18 hours
The pipeline SHALL run a database prefetch job ahead of the dependency scan that
downloads the vulnerability database and caches the result for at most 18
hours, so the database is downloaded only when the cache entry is older than
that window or missing. The dependency scan SHALL consume the prefetched cache
and SHALL NOT download a database itself. The configuration scan is unaffected
and does not consume the vulnerability database.

#### Scenario: Fresh cache skips the download
- **WHEN** the prefetch job runs and a cache entry younger than 18 hours exists
- **THEN** it reuses the cached database and performs no download

#### Scenario: Stale or missing cache downloads
- **WHEN** the prefetch job runs with no cache entry, or an entry older than 18 hours
- **THEN** it downloads the database and refreshes the cache

#### Scenario: SCA consumes the prefetched cache
- **WHEN** the dependency scan runs after the prefetch job
- **THEN** it reads the database from the prefetched cache location and downloads nothing

#### Scenario: Failed prefetch fails closed
- **WHEN** the prefetch job cannot produce a usable database, or the dependency scan is handed a cache location that holds none
- **THEN** the pipeline fails and the dependency scan reports the missing database instead of passing as clean

### Requirement: Trivy reports are published by the pipeline
The SCA and IaC jobs SHALL publish their SARIF reports as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing dependency gate keeps its report
- **WHEN** the SCA job fails on a blocking finding
- **THEN** `reports/trivy-sca.sarif` is available as a pipeline artifact

#### Scenario: Failing configuration gate keeps its report
- **WHEN** the IaC job fails on a blocking finding
- **THEN** `reports/trivy-iac.sarif` is available as a pipeline artifact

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
- **THEN** each names the artifact it will produce (for example the SPDX and CycloneDX SBOM and the OpenVEX and CycloneDX VEX for the supply-chain job, the image vulnerability SARIF and the ZAP report for the container scan and DAST)

#### Scenario: Deferred tools stay out of the pinned image file
- **WHEN** the deferred stages are inspected
- **THEN** the image build, container scan, DAST, and supply-chain jobs are declared and none of their tool images appears in `ci/tool-images.env`

#### Scenario: Digest guard stays green
- **WHEN** the digest guard runs after this change
- **THEN** it exits 0 because no deferred tool image was added to the pinned image file
