# Proposal

## Why

The first observed runs of the GitHub build workflow measured two defects the
hermetic suite could not see: the vulnerability-database handoff between the
`grype-db` prefetch twin and its consumers is intermittent on the shared
`grype-db` cache key (one run passed, the next failed with
`no prefetched vulnerability database in '.grypedb'` while the twin stayed
green), and the diff-scoped SAST scan fails on every pull request with a
SemgrepError — the baseline commit object is absent from the shallow checkout
(`git cat-file -e <base-sha>` exits 1 silently). Both break the fail-closed
chain the build stage exists to prove.

## What Changes

- Amend the build workflow's `grype-db` twin transport: the same-run handoff
  to `sca-prepare` and `sca` rides a named, run-scoped artifact — the twin
  publishes the database it produced (`if-no-files-found: error`,
  `retention-days: 1`) and the consumers download it by name — a transport
  that cannot be raced, skipped, scoped or evicted, the same mechanism the
  contract handoffs use. The platform's cache stays where it is reliable:
  the twin restores the shared `grype-db` entry (prefix fallback) for the
  18-hour skip-download, and carries no cache save of its own — the check
  workflow's twin maintains the shared entry.
- Amend the diff-scoped gates' tool-job checkouts: `sast` (build workflow) and
  `secrets` (check workflow) check out with `fetch-depth: 0` — the platform's
  diff base must exist in the fetched history for the tools' own baseline
  handling (semgrep `--baseline-commit`, kingfisher `--since-commit`).
- Amend the provider-agnostic prefetch wrapper (`ci/grype-db.sh`, measured
  third and fourth): a cache directory holding the stamp alone is treated as
  holding no database — the stamp is not the database — and the update's
  zero exit is verified after the fact: exit 0 means the database is
  verifiably in the cache dir, else the prefetch fails naming the empty
  cache; the poisoned entry self-heals when the check workflow's
  uncontended twin rewrites the shared entry.
- Amend the SCA preparation's scan scope (measured fifth, on the first run
  after the artifact handoff landed): the job's own tool directories
  (`.grype-bin`, `.grypedb`, `.tarball-cache`) are excluded from the source
  scan — within `dir:.` the go-module binary cataloger read the grype
  binary's linked modules and the gate blocked on its own scanner (a HIGH
  in the scanner binary with no fix version published). Scan-scope
  exclusions only; the committed VEX statements remain the only
  vulnerability exclusions.
- Re-freeze both amendments in the parameterized wiring suite (the twin's
  restore and artifact publication, the consumers' artifact downloads, and
  the full-history checkouts of the diff-scoped tool jobs).
- Update `README.md`: the prefetch-twin deviation names the artifact
  transport and the best-effort cache mechanics it avoids, and the measured
  accommodations gain the full-history checkout.
- No wrapper, no product code, no new tool, no new image: the amendments are
  adapter transport, checkout flags, and — measured fifth — the SCA
  preparation's scan scope (three never-source directories).

## Capabilities

### New Capabilities

None. The amendments land inside the capability that owns the GitHub adapter
and the prefetch, exactly as the measured accommodations of the first build
runs did.

### Modified Capabilities

- `build-toolchain`: amend the per-workflow prefetch requirement — the
  same-run handoff between a workflow's prefetch and its consuming gates SHALL
  be deterministic regardless of the shared entry's state (a losing
  reservation or an out-of-scope existing entry must not break the consuming
  preparations); amend the diff-scoped baseline requirement — the diff-scoped
  gates' tool jobs SHALL check out the full history the platform's diff base
  points into.

## Impact

- Modified: `.github/workflows/build.yml` (the `grype-db` twin's cache steps
  split into restore + save with an owned key; `sast` checkout full-depth),
  `.github/workflows/check.yml` (`secrets` checkout full-depth),
  `test/gates/test_github_adapter_wiring.py` (the twin and diff-scope checks
  re-frozen over both descriptors), `README.md`; measured amendment (run of
  2026-12-08): `ci/gates/sca.py` (the `_EXCLUDED_DIRS` scan scope gains the
  job's tool directories) and `test/gates/test_sca.py` (the contract
  re-frozen over it).
- Reused unchanged: `ci/gates/` except `sca.py` (measured above),
  `ci/run-*.sh`, `ci/install-grype.sh`,
  `ci/load-contract.sh`, `ci/tool-images.env`, the pnpm scripts. The one
  wrapper amendment (`ci/grype-db.sh`) is measured above and is
  provider-agnostic; the same two `actions/cache` subactions
  (`actions/cache/restore`, `actions/cache/save`) come from the
  already-pinned `actions/cache` commit SHA — no new action source, no new
  pin.
- No product behavior, no registry, no secrets, no BREAKING change. The SAST
  and SCA verdicts, their artifacts, and the 18-hour window are unchanged.
- Out of scope: the `package` and `secure` stages on GitHub, GHCR/OIDC (the
  fixed boundary), the GitLab adapter (its single pipeline graph has no
  cross-workflow race), the blocking policy, and any vulnerability
  exclusion beyond the committed VEX statements.
