# Tasks

## 1. The guarded recipe, test-first

- [x] 1.1 Red — extend `_workflow_rules_defects`'s expected recipe to the
  guarded rule (`$CI_PIPELINE_SOURCE == "merge_request_event" &&
  $CI_MERGE_REQUEST_SOURCE_PROJECT_ID == $CI_PROJECT_ID`) and add the
  deliberate bad sample: the committed recipe's merge-request rule
  *without* the same-project guard fails the check naming the missing
  restriction. Verify the red with `pnpm test:py` (the committed root
  still carries the old recipe, so the exact-match test fails).
- [x] 1.2 Green — update the root `.gitlab-ci.yml` workflow rules to the
  guarded recipe (comment naming the restriction, its reason and the
  date), and verify green with `pnpm test:py`: the committed root passes,
  the recipeless root and the fork recipe fail.

## 2. The documented asymmetry

- [x] 2.1 State the restriction on the GitLab adapter page: the workflow
  rules carry the same-project guard, a fork's merge request starts no
  pipeline, the reason is the monthly shared-runner budget, and the
  compensating verification lane is the trunk run on the ported `main`.
- [x] 2.2 State the GitHub side on the GitHub adapter page: the fork
  posture is unchanged (analysis evidence published, registry chains
  failed closed), the minutes carry no quota on a public repository, and
  the operator action *Require approval for first-time contributors*
  (Settings → Actions → General → Actions permissions) joins the
  operator-actions list.

## 3. Integration sweep

- [x] 3.1 Run the complete pinned set and report the real output:
  `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm
  build`, `pnpm test:py`. Verify every command exits 0.

## Workflow follow-up

- First real run after the change (the standing measured-facts pattern):
  a fork's GitLab merge request starts no pipeline, and a same-project
  merge request and the trunk runs behave exactly as before — record the
  observations with their dates.
- Archive the change after review.
