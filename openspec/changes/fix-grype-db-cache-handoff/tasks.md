# Tasks

Every task is a red-green-refactor increment: the failing test is written and
run first (`pnpm test:py`), then the minimal implementation, then refactor
with the suite green. `pnpm lint:py` rides along with every wiring-suite
change, `pnpm lint` with every other file. No task bypasses hooks or weakens
a check; every `ci/` gate file stays byte-identical throughout.

## 1. Wiring suite: the measured contracts, red first

- [x] 1.1 Extend the suite for the diff-scoped tool jobs' checkouts: the check descriptor freezes `secrets` and the build descriptor freezes `sast` declaring `with: fetch-depth: 0` on their `actions/checkout`; the check fails against the committed workflows and on an in-memory non-conforming sample (the full-depth checkout removed). Verify: `pnpm test:py` red, `pnpm lint:py`.
- [x] 1.2 Extend the suite for the twin's transport shape: the build descriptor freezes the `grype-db` twin's `.grypedb` restore (primary key `grype-db`, prefix fallback `grype-db`) and its save keyed `grype-db-build-${{ github.ref }}` skipped on an exact shared hit (`cache-hit: true`), and `sca-prepare`/`sca` restoring the owned key first with the shared prefix fallback; each check fails against the committed workflow and on an in-memory non-conforming sample (the save back on the shared key, the consumers without the fallback). Verify: `pnpm test:py` red, `pnpm lint:py`.

## 2. The workflows, green through the suite

- [x] 2.1 Green — `build.yml`: the `grype-db` twin's `.grypedb` step split into restore + save per the frozen shape, the `sca` and `sca-prepare` restores per the frozen shape, and the `sast` checkout carrying `fetch-depth: 0`; `check.yml`: the `secrets` checkout carrying `fetch-depth: 0`. Verify: `pnpm test:py` green, `pnpm lint`.
- [x] 2.2 Whole-suite check: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py` all green — report the real output of each.

## 3. Documentation

- [x] 3.1 Update `README.md`: the prefetch-twin deviation names the owned save key and the shared-restore fallback (the reservation race and the global-skip/scoped-restore mechanics it avoids), and the measured accommodations gain the full-history checkout of the diff-scoped tool jobs (the shallow clone lacking the pull request's base commit). Verify: every documented command runs as written.

## 4. Integration observation (CI-only wiring)

- [ ] 4.1 The operator pushes the branch and one real GitHub run is observed: on a pull request, `sast` resolves its diff base and scans the changes since it; `sca-prepare` reads the database its own run's twin produced — including on a run where the check workflow's twin races the same shared key; the evidence artifacts remain downloadable. If the platform measures a different behavior, record the fact as an amendment and re-freeze it in the wiring tests.
