# build-toolchain Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
