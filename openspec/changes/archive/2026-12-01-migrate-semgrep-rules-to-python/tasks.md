# Tasks

## 1. Revision resolution

- [x] 1.1 Write the failing unit tests for the rules-revision resolution (a pinned SHA is used verbatim; a fresh stamp reuses the cached SHA; a stale stamp refreshes through an injected fetcher; a fetch failure fails closed naming the source; a corrupt stamp is treated as no stamp — all against an injected clock), then implement the resolution layer in the new Python gate module; verify `pnpm test:py` is green and `pnpm lint:py` exits 0

## 2. Fetch, extract, and stamp

- [x] 2.1 Write the failing integration tests for the tarball flow against a stubbed fetcher and a sandbox cache (the tarball is extracted into the cache, the `.ok` stamp keeps its fields — `sha`, `version`, `tarball_sha256`, `groups`, `technologies`, `fetched` — so existing caches stay valid; a failed download leaves no stamp and exits non-zero), then implement the fetch-extract-stamp layer in the module; verify `pnpm test:py` is green with the bad sample (the failed download) failing closed

## 3. The security filter

- [x] 3.1 Write the failing unit tests for the filter over fixture YAML trees (only security-category rules survive; the technology allowlist matches; duplicate ids are disambiguated deterministically; unparsable files are skipped with a stderr note; a result with no rules fails closed), then port the embedded heredoc into the module as pure functions; verify `pnpm test:py` is green and the empty-result bad sample fails naming the outcome

## 4. The wrapper swap

- [x] 4.1 Reduce `ci/semgrep-rules.sh` to the thin uniform wrapper (`exec python3 -m gates.semgrep_rules` with `PYTHONPATH` set, the `ci/check-digests.sh` pattern) and add a subprocess test asserting the stdout contract (the printed `rules.json` path) and exit codes; verify `pnpm test:py` is green, the existing `test_sast.py` sandbox stub of the script stays valid (the `ci/run-sast.sh` call site is untouched), and the bad sample fails (an empty cache with an unreachable source exits non-zero naming the prerequisite)

## 5. Pinned tooling and documentation

- [x] 5.1 Add the exact `PyYAML` pin to `requirements.txt` and update the README's Python-bootstrap and rules-prefetch sections (the local rebuild uses only the pinned tooling; the CI sast job keeps its documented `apk add` tracking pin); verify the documented virtualenv bootstrap installs the pin as written, a fresh sandbox rebuild of the rule set needs no ad-hoc package installation, and `pnpm test:py` stays green

## 6. Integration verification

- [x] 6.1 Run the full local surface (`pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py`) on the clean tree with real output reported, then exercise the local SAST gate end to end: the clean tree passes, a deliberate finding fixture blocks the gate and names the file, the run leaves tracked files unchanged (`git status --short` clean), and the rule-set cache path works with a pre-existing cache entry (layout compatibility)

## Workflow follow-up

- Archive the change only after the rule-set rebuild has been observed both succeeding on a stubbed clean source and failing closed on its deliberate samples (project archive guidance).
- After archive, `PyYAML` in `requirements.txt` joins the pinned versions needing an occasional explicit, reviewable refresh, alongside pytest and ruff.
