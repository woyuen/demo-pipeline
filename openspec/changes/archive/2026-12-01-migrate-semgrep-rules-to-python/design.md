# Design

## Context

`ci/semgrep-rules.sh` (149 lines) resolves the rules revision (a pinned SHA
or the upstream default branch cached for at most 3 days), downloads and
extracts the rules tarball, then filters it through an embedded Python
heredoc (PyYAML) into one `rules.json`; `ci/run-sast.sh` consumes the path
it prints. Measured facts that shape the migration:

- The Semgrep image ships `python3` (3.12.16 measured) — the module can run
  where the tool runs; PyYAML arrives there through the job's documented
  `apk add` tracking pin.
- Locally the filter is broken on the rebuild path: the mise interpreter and
  the project virtualenv provide no `yaml` (measured), `requirements.txt`
  pins only pytest and ruff, and the local cache stamp is already past its
  3-day window (121 hours) — the next rebuild against a moved upstream
  revision fails with "is PyYAML installed?".
- `test_residual_shell.py` covers the installers and both database
  prefetches; nothing covers this script — the only untested supply-chain
  logic under `ci/`.

## Goals / Non-Goals

**Goals:**

- The rule-set builder becomes a Python module with hermetic tests (injected
  clock and fetcher), preserving every observable behavior: pin source,
  revision resolution, the 3-day window, cache layout and `.ok` stamp,
  filter semantics, stdout contract, fail-closed outcomes.
- The local rebuild path works on pinned tooling alone: PyYAML becomes an
  exact pin in `requirements.txt`, provisioned by the documented bootstrap.

**Non-Goals:**

- No rules-list, filter-semantics, cache-layout, job-topology, or hook
  change; no provider YAML touched.
- The CI sast job's `apk add` PyYAML stays as the documented tracking-pin
  exception.
- `vuln-db.sh`, `grype-db.sh`, `run-sign.sh` stay shell (their images carry
  no `python3` — measured).

## Decisions

### D1. One module, stdlib plus PyYAML

`ci/gates/semgrep_rules.py` absorbs the whole script: `urllib.request`
replaces `curl`, `tarfile` replaces `tar`, `hashlib` replaces `sha256sum`,
`time`/`os.stat` replace `date`/`stat`, and the embedded heredoc becomes
the module's filter functions over `yaml`. Fail-closed semantics are
preserved exactly: an unreachable source with an empty cache exits non-zero
naming the source; a filter result with no rules exits non-zero; a corrupt
stamp is treated as no stamp. The `.ok` stamp keeps its fields (`sha`,
`version`, `tarball_sha256`, `groups`, `technologies`, `fetched`) so
existing caches remain valid across the migration.

*Rejected:* vendoring or hand-rolling a YAML parser (a hand-written parser
in a security pipeline is the class of thing this project refuses; stdlib
has no YAML).

### D2. The wrapper pattern, the stdout contract preserved

`ci/semgrep-rules.sh` becomes the thin uniform wrapper — `exec python3 -m
gates.semgrep_rules` with `PYTHONPATH` set, the `ci/check-digests.sh`
pattern — so `ci/run-sast.sh`'s call site (`rules=$(ci/semgrep-rules.sh)`)
is untouched and the existing `test_sast.py` sandbox stub of the script
stays valid: stdout is the printed `rules.json` path, exit codes are the
verdict.

*Rejected:* invoking the module directly from `run-sast.sh` — it would break
the uniform-wrapper call convention and every sandbox stub for a saving of
one 9-line file.

### D3. PyYAML: pinned locally, the apk exception unchanged in CI

`PyYAML` joins `requirements.txt` as an exact pin — provisioned by the
documented virtualenv bootstrap, scanned by the SCA gate, linted tree
unchanged — the ruff precedent from the 2026-11-29 migration. In CI the
Semgrep image keeps its `apk add` (a tracking pin, not an integrity pin;
the Python there rides the digest-pinned image). The module therefore runs
on Python 3.12 (the Semgrep image) and 3.13 (local mise, `PYTHON_IMAGE`)
using only stable stdlib APIs plus `yaml`.

*Rejected:* building the rule set in the sast preparation job — the
preparation jobs are stdlib-only by design, PyYAML is not stdlib, and the
build stays where PyYAML already exists; switching the sast job to a
different base image — the operator decision of 2026-11-28 keeps the
Semgrep image as the gate's runtime.

### D4. Tests: what becomes testable, and at which level

- **Unit (pure functions, the bulk):** revision resolution (pinned SHA used
  verbatim; a fresh stamp reuses the cached SHA; a stale stamp refreshes
  through the injected fetcher; a fetch failure fails closed), the corrupt
  stamp case, and the filter itself over fixture YAML trees — security
  category only, technology match, deterministic id disambiguation,
  unparsable files skipped, an empty result failing closed.
- **Integration (injected seams, subprocess):** the fetch-extract-stamp flow
  against a stubbed fetcher and a sandbox cache (the seam pattern
  `test_residual_shell.py` already uses for wget and date); the wrapper
  under `subprocess` asserting the stdout contract.
- **No new e2e level:** the local gate end-to-end (clean tree passes, a
  finding fixture blocks, tracked files untouched) is the apply-time
  verification the archive guidance requires anyway.

### D5. Pins, parity, boundary — unchanged except one addition

Single sources stay: the rules revision in `ci/semgrep-rules.list` (pinned
SHA or the 3-day floating refresh), tool images in `ci/tool-images.env`
(the Semgrep image is untouched, digest-pinned as before), tool release
versions in `ci/tool-versions.list`, the local interpreter in `mise.toml`
(3.13), dev tooling in `requirements.txt` — which gains exactly one
reviewable entry, PyYAML, refreshed by the same explicit-change procedure as
pytest and ruff. Local Semgrep and Kingfisher keep their mise pins at
version parity with the CI images — untouched. No provider YAML file
changes, so the adapter boundary is untouched. OIDC trust is unchanged and
out of scope here; no token exchange is involved.

## Risks / Trade-offs

- [`urllib` instead of `curl` (redirects, TLS edge cases)] → the GitHub API
  and codeload endpoints are plain HTTPS with simple redirects; any fetch
  error fails closed naming the source, the same message contract as today.
- [Interpreter spread: 3.12 in the Semgrep image, 3.13 locally] → the
  module uses only stable stdlib APIs plus `yaml`; the suite runs on 3.13
  locally and the CI gate-logic job exercises the same code on the image's
  interpreter.
- [A moved upstream revision changes the rule set under a green gate] → the
  exposure is today's, unchanged: the pin flow is preserved exactly, and it
  gains the tests it never had.
- [PyYAML joins the SCA-scanned surface] → intended; a CRITICAL or HIGH
  finding blocks under the standing policy like any other dependency.

## Migration Plan

Tests red first (resolution, fetch flow, filter), then the module, then the
wrapper swap (the interface is byte-identical, so `run-sast.sh` and its
sandbox stubs need no change), then the `requirements.txt` pin and the
README, then the full suite plus a local rebuild verification. Rollback is a
git revert: the previous script returns, and the cache layout is compatible
in both directions.

## Open Questions

None blocking. The module name (`gates.semgrep_rules` versus `gates.rules`)
settles at implementation; the wrapper path, stdout contract, and pin
sources are fixed either way.
