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
  The first amendment (an owned save key) was measured and rejected: the
  handoff failed again with the twin green — the cache is best-effort by
  construction, and the same-run handoff must not ride it (design D1).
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
- No wrapper or product change; the suite re-freezes both forms. The one
  gate-logic amendment is the measured D5 scan scope (below).

**Non-Goals**

- No new action source: `actions/cache/restore` and `actions/cache/save` live
  in the same commit the monolithic `actions/cache` pin resolves.
- No artifact-based DB transport, no per-workflow-only keys that abandon the
  shared entry, no change to the GitLab adapter (its single pipeline graph
  has no cross-workflow race).

## Decisions

### D1. The twin restores the shared entry and publishes the database as a run-scoped artifact; no cache save of its own

The first amendment (an owned save key `grype-db-build-${{ github.ref }}`,
restore-only consumers with a shared fallback) was **measured and rejected**:
the handoff failed again with the twin green, on a key nothing could contest
— the platform's cache is best-effort by construction (reservation races,
global skip against a scoped restore, the 10 GB quota's LRU eviction), and
owning a key narrows the exposure without leaving the class. The same-run
handoff therefore moves off the cache entirely: the twin publishes the
database it produced as the named artifact `grype-db`
(`actions/upload-artifact`, `if-no-files-found: error` so a twin that
produced nothing fails closed, `retention-days: 1` to bound the storage), and
its consumers download it by name — the platform's run-scoped, unconditioned
transport, already proven by the contract handoffs. The twin keeps the
restore of the shared `grype-db` entry (prefix fallback — the check
workflow's entry, this run's earlier saves) for the 18-hour
restore-plus-early-exit, and carries **no cache save**: a lost, skipped or
evicted save now costs only a redundant download on a later run, never a
fail-closed consumer; the check workflow's twin maintains the shared entry.
The `.tarball-cache` step stays monolithic — a lost tarball save only costs a
re-download at job start. *Rejected:* any cache-keyed save on the twin
(measured twice); artifact-per-consumer uploads (one artifact, two
downloaders); retention beyond one day (artifacts count against the
repository's storage quota).

### D2. The consumers download the artifact by name; their cache steps go

`sca-prepare` and `sca` replace their `.grypedb` cache steps with
`actions/download-artifact` (name `grype-db`, path `.grypedb`) — the
deterministic source, the same shape as the contract handoffs. The runner
extracts the artifact before the container starts; the preparation and the
scan read it through the mount as before. The `sca` job keeps its
`.tarball-cache` cache step (version-keyed, pull-push twin). *Rejected:*
keeping a cache restore beside the artifact (two sources for one input; the
cache would be shadowed in every case it can serve).

### D3. A stamp is not a database: the prefetch verifies the files it stands for

The artifact run measured the *origin* of the poisoned state this change
began from: the cache save actions' post-steps run **even on failed jobs**,
so a consumer whose restore missed could still save its empty or
stamp-bearing cache directory under the shared key, and the prefix fallback
propagated that stamp-only entry to every later restore. The prefetch script
(`ci/grype-db.sh`) trusted the stamp: a fresh stamp early-exits without
checking that the database files exist, so the twin reported success while
publishing an empty directory — its own artifact upload then failed closed
(`if-no-files-found: error`, the designed guard, realized in production).
The fix is in the provider-agnostic wrapper, and it is self-healing for both
providers: a cache directory with no file besides the stamp is treated as no
stamp (the download runs), and the check workflow's twin — whose save is
uncontended — rewrites the shared entry with a real database on its next
run, curing the poison without operator action.

The next artifact run measured the *second* trust point: even with the
stamp gate active, the twin exited 0 with an empty cache — **the update's
own exit code is not a database either**. `grype db update` has exit-0 paths
that leave nothing behind (its 'no update available' path writes no file),
and the wrapper then stamped the empty cache and reported success. The
wrapper therefore verifies the database *after* the update, before the
stamp: exit 0 means the database is verifiably in the cache dir, else the
prefetch fails naming the empty cache. *Rejected:* deleting the
stamp in the workflow before the script (gate logic in the YAML); hardcoding
grype's file names (the any-file-but-the-stamp check stays tool-agnostic);
an `include-hidden-files: true` upload (the DB files are not hidden; the
stamp alone must never pass).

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

### D5. The scan never catalogues the jobs' own tool directories

The first real run after the artifact handoff landed measured a fifth fact:
the scan passed the preparation and then blocked on findings located in the
scanner's own binary — the SARIF named `/.grype-bin/grype` with
`stdlib@go1.27.3` (medium), `github.com/blakesmith/ar` (high, no fix version
published) and the same package (low). The scan target `dir:.` covers the
whole workspace, and the job itself creates the scratch directories inside
it: `.grype-bin` (the writable bin mount the pinned Alpine image installs
grype through), `.grypedb` (the prefetched database) and `.tarball-cache`
(the release tarballs). Within it, syft's go-module binary cataloger reads
the modules linked into the grype binary, so the gate blocked on its own
scanner — a tool, not the product's committed dependency graph.

The fix rides the preparation's existing scan-scope policy
(`ci/gates/sca.py` `_EXCLUDED_DIRS`, the same class as `.semgrep-cache*`):
the three directories are excluded from the scan. *Rejected:* a VEX
statement justifying the finding (the high advisory publishes no fix
version, so no `not_affected` statement can honestly name a fix, and the
finding is real — in the tool, not the product); pinning an older grype
without the linked advisory (weakening the gate to go green); relying on
`.gitignore` (the scan scope is the preparation's explicit policy, and the
scratch directories are created at job time, not tracked state). The
exclusions are scan scope only: the committed VEX statements remain the
only vulnerability exclusions, and the gate's blocking policy is
unchanged.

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
