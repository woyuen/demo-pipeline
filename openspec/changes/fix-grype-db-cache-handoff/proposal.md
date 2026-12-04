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

- Amend the build workflow's `grype-db` twin transport: it restores the shared
  `grype-db` entry (prefix fallback) but saves the database under a key it owns
  exclusively — `grype-db-build-${{ github.ref }}` — so its save can never lose
  a reservation race against the check workflow's prefetch job nor be skipped
  by a globally-existing but out-of-scope entry; `sca-prepare` and `sca`
  restore that owned key first, with the shared prefix as fallback, so a fresh
  shared entry still short-circuits the download (the 18-hour reuse is kept).
- Amend the twin's save to be skipped only when the restore hit the shared
  entry exactly (`cache-hit: true`); the consumers' fallback makes that case
  deterministic too.
- Amend the diff-scoped gates' tool-job checkouts: `sast` (build workflow) and
  `secrets` (check workflow) check out with `fetch-depth: 0` — the platform's
  diff base must exist in the fetched history for the tools' own baseline
  handling (semgrep `--baseline-commit`, kingfisher `--since-commit`).
- Re-freeze both amendments in the parameterized wiring suite (the twin's
  restore/save shape, the consumers' cache restores, and the full-history
  checkouts of the diff-scoped tool jobs).
- Update `README.md`: the prefetch-twin deviation's cache keys, and the
  measured accommodations gain the full-history checkout.
- No gate logic, no wrapper, no product code, no new tool, no new image: the
  amendments are adapter transport and checkout flags only.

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
  re-frozen over both descriptors), `README.md`.
- Reused unchanged: `ci/gates/`, `ci/run-*.sh`, `ci/grype-db.sh`,
  `ci/install-grype.sh`, `ci/load-contract.sh`, `ci/tool-images.env`, the pnpm
  scripts. The same two `actions/cache` subactions (`actions/cache/restore`,
  `actions/cache/save`) come from the already-pinned `actions/cache` commit
  SHA — no new action source, no new pin.
- No product behavior, no registry, no secrets, no BREAKING change. The SAST
  and SCA verdicts, their artifacts, and the 18-hour window are unchanged.
- Out of scope: the `package` and `secure` stages on GitHub, GHCR/OIDC (the
  fixed boundary), the GitLab adapter (its single pipeline graph has no
  cross-workflow race), and any change to gate logic or blocking policy.
