# Spec Delta

## MODIFIED Requirements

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
