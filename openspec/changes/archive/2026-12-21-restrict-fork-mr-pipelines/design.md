# Design

## Context

See `proposal.md` — Why. The state that shapes this design:

- The GitLab root's dedup `workflow: rules` are exactly two conditions —
  `$CI_PIPELINE_SOURCE == "merge_request_event"` and
  `$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH` — and the wiring suite
  (`_workflow_rules_defects` in `ci/common/gates/tests/test_adapter_wiring.py`)
  asserts the recipe **exact-match**, with deliberate bad samples for the
  missing-rules and open-recipe shapes. Any rule change is a suite change.
- The repositories are going public; the merge flow is GitHub-authority
  (the recorded convention): GitLab verifies only the trunk. A fork's
  merge request on GitLab is therefore a pipeline nobody will ever merge —
  pure minutes cost.
- The free tier's ~400 shared-runner minutes per month are shared by the
  trunk runs (~6 minutes each). A handful of fork merge requests starve
  the trunk.
- On GitHub the minutes are free for public repositories, the fork
  posture (unprivileged run, evidence published, registry chains failed
  closed) is documented design, and the abuse guard is an operator
  setting, not a pipeline property.

## Goals / Non-Goals

**Goals:**

- A fork's GitLab merge request starts no pipeline; the monthly
  shared-runner budget stays dedicated to the trunk.
- The wiring suite enforces the new recipe offline, with the fork recipe
  as a deliberate bad sample.
- The asymmetry between the providers is stated once per adapter page.

**Non-Goals:**

- No job, gate, wrapper, threshold or contract changes — the pipelines
  that do run are byte-for-byte the current ones.
- No GitHub trigger filtering: filtering fork pull requests in the caller
  would contradict the documented fork posture and the contribution flow.
- No runner purchase, quota change or instance-runner toggling.

## Decisions

**D1 — The same-project guard lives in the merge-request rule.**
The GitLab merge-request rule becomes
`$CI_PIPELINE_SOURCE == "merge_request_event" && $CI_MERGE_REQUEST_SOURCE_PROJECT_ID == $CI_PROJECT_ID`.
Both predefined variables are defined in merge-request pipelines; the
comparison is exact, and a fork's source project id never equals the
project's. The branch rule is unchanged — the trunk pipeline is untouched.
Rejected: disabling instance runners for merge requests entirely (the
operator toggle is absent on current versions, and same-project
merge-request pipelines are still useful verification for branches).
Rejected: guarding at the job level (`workflow:` is the only place every
job inherits without repeating the condition).

**D2 — The suite asserts the new recipe and refuses the fork recipe.**
`_workflow_rules_defects` expected list becomes the guarded recipe; a new
deliberate bad sample (the merge-request rule without the same-project
guard, i.e. the old recipe) fails the check naming the missing restriction.
The failure text keeps the current vocabulary (the root's rules versus the
recipe) so the diagnosis reads the same way.

**D3 — GitHub keeps the fork posture; the guard is an operator action.**
The caller, the composites and the fork-safety consequences are untouched.
The GitHub adapter page's operator-actions section gains the
*Require approval for first-time contributors* setting (Settings → Actions
→ General → Actions permissions), beside the org allowlist. The GitLab
adapter page states the same-project restriction with its reason (the
monthly shared-runner budget), and the workflow-rules comment in the root
names the restriction and its date.

**D4 — The trunk verification lane is the compensating control.**
External contributions are verified where the design already pays for it:
the GitHub pull_request run (free, unprivileged), and the GitLab trunk run
on the ported `main` (the merge-authority flow). Nothing about the
evidence chain changes.

## Risks / Trade-offs

- [A same-project merge request pipeline consumes minutes too] → accepted:
  the MR pipelines are the maintainer's own verification lane, opened by
  the account that owns the budget.
- [A fork contributor's GitLab change request gets no feedback] → the
  documented flow answers it: contributions go through GitHub (the merge
  authority); a GitLab fork change request is verified when its commits
  reach the trunk. The CONTRIBUTING page already directs pull requests to
  GitHub.
- [The exact-match recipe assertion is stricter than needed] → kept: it
  is the existing contract, and the recipe is exactly two conditions —
  drift is the thing the suite exists to catch.

## Migration Plan

One commit, test-first: the red sample (a merge-request rule without the
guard fails), the guarded rule lands green with the suite, the two adapter
pages carry the asymmetry. Rollback is revert — the recipe returns to the
unguarded two conditions.

## Test Plan — why each verification lives where it does

- The trigger policy is asserted offline by the wiring suite
  (`pnpm test:py`) — the only enforcement point that runs on every push
  without spending a platform run: the guarded recipe passes, the old
  recipe (no guard) and the recipeless root fail naming the defect.
- The platform behavior (a fork's GitLab merge request starting no
  pipeline) is verified on the platforms' next runs — the standing
  measured-facts pattern, recorded when the runs happen.
- The full pinned sweep (`pnpm lint`, `pnpm lint:py`, `pnpm typecheck`,
  `pnpm test`, `pnpm build`, `pnpm test:py`) closes the change.
