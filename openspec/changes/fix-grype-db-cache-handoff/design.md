# Design

## Context

See `proposal.md` — Why. The two measured defects, from the build workflow's
first real runs after the `add-github-actions-build-pipeline` change:

- **The cache handoff is intermittent.** One run passed end to end; the next
  failed `sca-prepare` with `no prefetched vulnerability database in
  '.grypedb'` while its `grype-db` twin stayed green. Two platform mechanics
  produce that symptom on the shared `grype-db` key, and both contradict the
  D4 assumption ("a save is skipped when the exact key exists — benign"):
  1. *The reservation race.* Both workflows declare a prefetch twin; on one
     push they save the same key concurrently. The loser's save fails with
     `Unable to reserve cache with key "grype-db", another job may be
     creating this cache` — a warning that does not fail the job and leaves
     no entry. The winner commits minutes later, but the loser's consumers
     cannot wait for the other workflow's job (the cross-workflow need the
     twin exists to replace).
  2. *Global skip, scoped restore.* The save's "already exists" check is
     global by key, while the restore is branch-scoped: a pull-request run's
     twin can see its save skipped because an entry exists on another branch,
     and the same-run consumers cannot restore that out-of-scope entry.
- **The SAST scan fails on pull requests.** The SARIF names it:
  `git cat-file -e <base-sha>` exits 1 with no output — `cat-file -e`'s
  silent missing-object contract. `actions/checkout` fetches depth 1 by
  default, so the pull request's base commit is absent from the fetched
  history and semgrep's `BaselineHandler` aborts before scanning. The same
  mechanism reaches the check workflow's `secrets` job statically: the
  preparation bakes `--since-commit <baseline>` into kingfisher's argv
  (`ci/gates/secrets.py`), which the tool resolves through git inside the
  container. Git itself works as root in the containers (no dubious-ownership
  fatal in the captured output).

The state this builds on: the delivered build workflow (archived change
`2026-12-04-add-github-actions-build-pipeline`), the parameterized wiring
suite over the two descriptors, and the shared `actions/cache` commit SHA
already pinned in both workflows.

## Goals / Non-Goals

**Goals**

- The twin → consumer database handoff inside one workflow run is
  deterministic, whatever the shared entry's state.
- The 18-hour cross-run reuse survives: a fresh shared entry still makes the
  twin a restore-plus-early-exit and the consumers read it.
- The pull-request diff bases resolve in the tool jobs' containers.
- No gate logic, wrapper, or product change; the suite re-freezes both forms.

**Non-Goals**

- No new action source: `actions/cache/restore` and `actions/cache/save` live
  in the same commit the monolithic `actions/cache` pin resolves.
- No artifact-based DB transport, no per-workflow-only keys that abandon the
  shared entry, no change to the GitLab adapter (its single pipeline graph
  has no cross-workflow race).

## Decisions

### D1. The twin saves under a key its workflow alone declares; the shared key is the restore fallback

`grype-db` (build workflow): the `.grypedb` restore keeps the shared primary
key `grype-db` with the prefix fallback `grype-db` (so the twin can reuse the
check workflow's fresh entry, its own previous owned entry, or a stale shared
entry that the committed script then refreshes); the save — split out into
`actions/cache/save` — writes `grype-db-build-${{ github.ref }}`, a key no
check-workflow job declares and no other ref of this workflow writes
concurrently (the per-ref concurrency group already serializes same-ref
runs). Its save can therefore neither lose a reservation nor be skipped by a
globally-existing, out-of-scope entry. The save is skipped only when the
restore hit the shared entry exactly (`cache-hit: true`): the consumers then
restore the shared entry themselves through their own fallback, deterministically.
The `.tarball-cache` step stays monolithic — a lost tarball save only costs a
re-download at job start, never a fail-closed consumer. *Rejected:* keeping
one shared save key (the measured race); a workflow-suffixed key without the
ref (two build runs on different refs can still be concurrent); dropping the
twin's save entirely (the same-run consumers would miss a freshly downloaded
database deterministically, the exact defect being fixed).

### D2. The consumers restore the owned key first, the shared prefix as fallback

`sca-prepare` and `sca` restore `.grypedb` with primary key
`grype-db-build-${{ github.ref }}` and restore-keys `grype-db`: the twin's
save is their deterministic hit; a twin that early-exited on a fresh shared
entry (no save) falls back to the shared entry, which the run's own twin just
restored successfully — same scope, committed earlier. The `sca` job's
monolithic cache step keeps its primary on the owned key, so its post-job
save either lands (uncontended) or is skipped because the twin already
committed the exact key in the same run. *Rejected:* prefix-only restores on
the consumers (no primary = no deterministic owned hit).

### D3. The diff-scoped tool jobs check out the full history

`sast` (build workflow) and `secrets` (check workflow) set
`with: fetch-depth: 0` on their `actions/checkout` — the two tool jobs whose
wrapper's tool resolves the platform diff base through git. The preparations
only validate the baseline's format and touch no git. The other jobs keep the
shallow default (no gate reads history; `gate-logic`'s wrappers run pytest
over the working tree). *Rejected:* full-depth everywhere (heavier checkouts
for zero benefit); a runner-side git fetch before the container run (moves
adapter logic into the workflow the wrapper pattern avoids).

### D4. The suite re-freezes both forms; the spec carries the measured contracts

The parameterized suite grows two checks: the diff-scoped tool jobs'
checkouts declare `fetch-depth: 0` (per descriptor: the check descriptor's
`secrets`, the build descriptor's `sast`), and the build descriptor's twin
shape becomes restore (`grype-db` + prefix fallback) + save
(`grype-db-build-${{ github.ref }}`, skipped on an exact shared hit), with
the consumers' restore shape frozen beside it. Each check keeps its
non-conforming mutation. The delta spec amends the per-workflow-prefetch and
diff-scoped-baseline requirements with the deterministic-handoff and
full-history scenarios; the README's twin deviation names the owned save key
and the fallback.

## Risks / Trade-offs

- [The owned key fragments the cache: each ref keeps its own entry] → bounded
  and aligned with the platform's own restore scoping (a run could never
  restore another branch's entry anyway); the shared `grype-db` entry from
  the check workflow remains the cross-branch fallback, and the twin's
  restore-plus-early-exit keeps the 18-hour window.
- [A twin that early-exits on a shared hit leaves no owned entry] → the
  consumers' fallback hits the shared entry itself — the same state the twin
  validated as fresh; deterministic.
- [Cache storage doubles for the DB entries across refs] → entries age out of
  the platform's LRU; the shared entry remains the cheap cross-branch path.

## Migration Plan

1. Red-green the suite: the new twin and full-history checks fail against the
   committed workflows, then the workflows move to the measured forms.
2. One real run on GitHub re-proves the wiring: `sast` green on a pull
   request (the baseline resolves), and `sca-prepare`/`sca` green on runs
   where both workflows' twins race.
3. Rollback: a single `git revert` — no gate logic or product change; the
   GitLab pipeline is untouched throughout.

## Open Questions

- None: both defects are measured, and the fixes ride forms the platform's
  documented cache and checkout semantics support; the remaining observation
  is the next real run's confirmation.
