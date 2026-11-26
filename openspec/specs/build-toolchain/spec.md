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
The secret scan SHALL write `reports/kingfisher.sarif` and the static analysis
SHALL write `reports/semgrep.sarif`, in every mode. Both scanners run one
rule set — for the analysis, security-category rules matched to this stack at
every severity. Any reported finding MUST block by default; setting
`SAST_BLOCKING=false` or `SECRETS_BLOCKING=false` SHALL downgrade findings to
report-only while the reports are still written, and a scan error MUST block
in every mode. The reports MUST be ignored by version control.

#### Scenario: Secret report written
- **WHEN** the secret scan runs on a clean tree
- **THEN** it exits 0 and `reports/kingfisher.sarif` exists with no findings

#### Scenario: Analysis finding blocks
- **WHEN** a source file contains a static-analysis finding from the rule set
- **THEN** the analysis exits non-zero and the finding is present in `reports/semgrep.sarif`

#### Scenario: Observe-only mode reports without blocking
- **WHEN** `SAST_BLOCKING=false` or `SECRETS_BLOCKING=false` is set and findings exist
- **THEN** the gate exits 0 and the findings remain in the SARIF report

#### Scenario: Reports are not committed
- **WHEN** the repository ignores are inspected
- **THEN** `reports/`, `dist/`, coverage and scanner caches are ignored
