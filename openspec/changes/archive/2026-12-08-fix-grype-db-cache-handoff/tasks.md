# Tasks

Every task is a red-green-refactor increment: the failing test is written and
run first (`pnpm test:py`), then the minimal implementation, then refactor
with the suite green. `pnpm lint:py` rides along with every wiring-suite
change, `pnpm lint` with every other file. No task bypasses hooks or weakens
a check; every `ci/` gate file stays byte-identical throughout.

## 1. Wiring suite: the measured contracts, red first

- [x] 1.1 Extend the suite for the diff-scoped tool jobs' checkouts: the check descriptor freezes `secrets` and the build descriptor freezes `sast` declaring `with: fetch-depth: 0` on their `actions/checkout`; the check fails against the committed workflows and on an in-memory non-conforming sample (the full-depth checkout removed). Verify: `pnpm test:py` red, `pnpm lint:py`.
- [x] 1.2 Extend the suite for the twin's transport shape (amended after the owned-key attempt was measured failing again — design D1): the build descriptor freezes the `grype-db` twin's `.grypedb` restore (primary key `grype-db`, prefix fallback), its artifact publication (`grype-db`, path `.grypedb`, `if-no-files-found: error`, `retention-days: 1`) and the absence of any cache save on the twin; `sca-prepare`/`sca` download the `grype-db` artifact by name; each check fails against the committed workflow and on an in-memory non-conforming sample (an upload that skips failures, a consumer downloading under the wrong name). Verify: `pnpm test:py` red, `pnpm lint:py`.
- [x] 1.3 Extend the hermetic prefetch tests for the measured third fact (design D3): a fresh stamp with no database file downloads; the reuse test's cache gains the database file the stamp stands for; both fail (the new one) or pass against the committed wrapper as appropriate, and the wrapper fix turns them green. Verify: `pnpm test:py` red then green, `pnpm lint:py`.

## 2. The workflows, green through the suite

- [x] 2.1 Green — `build.yml`: the twin's `.grypedb` save step removed and its publication step added, the `sca` and `sca-prepare` cache steps replaced by the artifact download, the `sast` checkout carrying `fetch-depth: 0`; `check.yml`: the `secrets` checkout carrying `fetch-depth: 0`. Verify: `pnpm test:py` green, `pnpm lint`.
- [x] 2.2 Whole-suite check: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py` all green — report the real output of each.

## 3. Documentation

- [x] 3.1 Update `README.md`: the prefetch-twin deviation names the artifact transport and the best-effort cache mechanics it avoids (the reservation race, the global-skip/scoped-restore mechanics, and the measured refutation of the owned-key attempt), and the measured accommodations keep the full-history checkout of the diff-scoped tool jobs. Verify: every documented command runs as written.

## 4. Integration observation (CI-only wiring)

- [x] 4.1 The operator pushes the branch and one real GitHub run is observed: on a pull request, `sast` resolves its diff base and scans the changes since it; `sca-prepare` reads the database its own run's twin produced — including on a run where the check workflow's twin races the same shared key; the evidence artifacts remain downloadable. If the platform measures a different behavior, record the fact as an amendment and re-freeze it in the wiring tests. *Measured (run of 2026-12-08): the artifact handoff held — `sca-prepare` validated the twin's database and `sca` ran — but the scan blocked on findings located in the scanner's own binary (`/.grype-bin/grype`), amended as section 5. Measured (run after the section-5 amendment): the gates run green end to end — operator confirmation, 2026-12-08.*

## 5. Measured amendment: the scan never catalogues the jobs' own tool directories

The real run measured a fifth fact (design D5): the scan's `dir:.` target
includes the scratch directories the job itself creates (`.grype-bin`, the
writable bin mount; `.grypedb`; `.tarball-cache`), and the go-module binary
cataloger reads the grype binary's linked modules — `stdlib@go1.27.3`
(medium), `github.com/blakesmith/ar` (high, no fix version published; low) —
so the gate blocked on its own scanner. The exclusions are the preparation's
scan-scope policy (`ci/gates/sca.py` `_EXCLUDED_DIRS`, the same class as
`.semgrep-cache*`), not vulnerability exclusions: the committed VEX
statements remain the only vulnerability exclusions. A VEX statement cannot
justify the high finding (no fix version exists), and pinning an older
grype would weaken the gate; the directories are never repository source.

- [x] 5.1 Red-green the SCA gate suite: the contract's `SCA_ARGS` excludes the job scratch directories (`.grype-bin`, `.grypedb`, `.tarball-cache`) — the check fails against the committed preparation, then the `_EXCLUDED_DIRS` amendment turns it green. Verify: `pnpm test:py` red then green, `pnpm lint:py`.
- [x] 5.2 Record the amendment in the proposal (What Changes, Impact), the design (D5), and the README's SCA verification section; whole-suite check: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py` all green — report the real output of each.
