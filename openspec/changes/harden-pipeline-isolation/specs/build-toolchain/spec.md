# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
rules with the same effect: merge-request pipelines for change requests,
branch pipelines only for the default branch, and an open merge request
suppresses the branch pipeline — never both for one state. A push to a
branch without an open change request starts no pipeline on either
provider; the feedback moves to the change request. The trigger policy
SHALL be asserted offline by the wiring suites, and the one-run-per-state
behavior is verified on the platforms' next runs.

#### Scenario: Trigger policy asserted offline
- **WHEN** the wiring suites parse the adapters
- **THEN** the GitHub caller declares its push filter to the default branch plus pull_request, the GitLab root declares the dedup workflow rules, and a sample missing either fails the suite naming the file

#### Scenario: One run per state on the platforms
- **WHEN** a commit is pushed to a branch with an open change request
- **THEN** exactly one pipeline starts for that state — the change-request run — and it alone builds, scans, and promotes that state

#### Scenario: Merge-request pipelines carry the diff base
- **WHEN** the GitLab merge-request pipeline runs
- **THEN** the diff-scoped gates' preparations receive the merge request diff base, so their scans are limited to the changes since it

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
