# Proposal

## Why

The two repositories are going public, and the pipeline runs on every merge
request — including merge requests opened from *forks* by anyone on the
internet. On GitHub a public repository's standard-runner minutes are free,
and the fork posture is the designed one (read-only token, registry writes
fail closed). On GitLab the free tier carries a hard ~400 shared-runner
minutes per month: a single fork's merge-request pipeline (~6 minutes)
spends them, and a flood of fork merge requests starves the trunk runs —
the builds, scans, signing and promotion that produce the evidence.

## What Changes

- **GitLab**: the root's dedup `workflow: rules` restrict the
  merge-request pipelines to change requests opened **within this project**
  (`$CI_MERGE_REQUEST_SOURCE_PROJECT_ID == $CI_PROJECT_ID`). A merge
  request from a fork starts no pipeline at all — the trunk runs (the
  branch pipelines on the default branch, fed by the ported `main`) are
  untouched and remain the verification lane.
- **The wiring suite enforces the new recipe offline**, with a new
  deliberate bad sample: a merge-request rule without the same-project
  restriction fails the check naming the missing guard.
- **GitHub: no pipeline change.** The `pull_request` trigger keeps running
  the full unprivileged posture for forks — that design stays (fork
  safety, evidence on the contribution, job-for-job parity), and on a
  public repository it costs nothing (standard-runner minutes are free).
  The protection on GitHub is the operator setting *Require approval for
  first-time contributors*, documented as an operator action in the
  GitHub adapter page.
- **The asymmetry is documented**: the GitLab adapter page and the GitHub
  adapter page each state what a fork's change request starts on their
  platform, and why the two answers differ (GitLab minutes, GitHub
  freedom).
- The merge-request pipelines that *do* run (same project) are unchanged:
  same jobs, same diff base, same contract transport.

## Capabilities

- **Modified**: `build-toolchain` — the "One pipeline run per commit state"
  requirement carries the same-project restriction on the GitLab
  merge-request pipelines and its offline assertion; a new requirement
  covers the runner-minute protection (what a fork's change request starts
  on each provider, and the operator action on GitHub).

### Out of scope

- Any change to the jobs, gates, wrappers or thresholds themselves — the
  trunk and same-project merge-request pipelines run exactly as before.
- GitHub trigger filters: the fork posture there is deliberate and free;
  only the operator action is documented.
- Repository/registry visibility settings (operator actions, outside the
  repository).
- Budget or runner-configuration changes beyond the workflow rules.
