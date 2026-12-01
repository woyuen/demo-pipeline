# Proposal

## Why

The Semgrep rule-set builder (`ci/semgrep-rules.sh`, 149 lines of shell with
an embedded Python filter) is the last supply-chain logic under `ci/` with
no test coverage — `test_residual_shell.py` covers the installers and the
two database prefetches, but nothing covers the rule-set provenance: the
pinned-or-resolved rules revision, the 3-day cache window, or the security
filter itself. It is also already half-Python: the real work (filtering the
rules to security-category rules matching the stack technologies, with
deterministic id disambiguation) is a Python heredoc embedded in bash that
only downloads, extracts, and manages a stamp around it.

The split hides a measured local defect: the filter imports PyYAML, which
is provisioned in CI (an `apk add` in the sast job, a documented tracking
pin) but pinned nowhere locally — `requirements.txt` holds only pytest and
ruff, and neither the mise interpreter nor the project virtualenv provides
`yaml` (measured). The local rule-set cache stamp is already past its 3-day
window, so the next local SAST run that meets a moved upstream rules
revision fails with "is PyYAML installed?" and pushes whoever hits it toward
an ad-hoc, unpinned `pip install` — the exact practice the pipeline exists
to refuse.

## What Changes

- **The rule-set builder becomes a Python module.** `ci/gates/semgrep_rules.py`
  (stdlib plus PyYAML: `urllib`, `tarfile`, `hashlib`, `time` for the fetch
  layer, `yaml` for the filter) replaces the bash download/extract/TTL logic
  and absorbs the embedded filter. `ci/semgrep-rules.sh` becomes a thin
  uniform wrapper (`exec python3 -m gates.semgrep_rules`, the
  `ci/check-digests.sh` pattern), so `ci/run-sast.sh`'s call site — stdout
  is the printed rules.json path, exit codes are the verdict — is unchanged,
  byte for byte.
- **Behavior is preserved, not redesigned.** Same rules groups and pin
  source (`ci/semgrep-rules.list`), same pinned-or-floating revision
  resolution with the same 3-day cache window, same cache layout under
  `.semgrep-cache/` (including the `.ok` stamp, so existing caches stay
  valid), same filter semantics, same fail-closed outcomes (unreachable
  source with an empty cache, a filter result with no rules, a corrupt
  stamp treated as no stamp).
- **PyYAML becomes a pinned local dependency.** It joins `requirements.txt`
  as an exact pin, provisioned by the documented virtualenv bootstrap and
  scanned by the SCA gate like pytest and ruff. The CI sast job keeps its
  existing `apk add` PyYAML on the Semgrep image — the documented tracking
  pin, unchanged.
- **The untested provenance logic gets hermetic tests.** The sha resolution
  (pinned, cached-fresh, stale, unreachable source) with an injected clock
  and fetcher; the tarball fetch, extract, and stamp with a stubbed fetch;
  the filter as pure functions over fixture YAML (security category,
  technology match, id disambiguation, unparsable files skipped, an empty
  result failing closed).
- **No BREAKING**: no public API route changes. No new security scanner is
  introduced — the existing tools keep producing exactly the artifacts they
  produce today (`reports/semgrep.sarif` from the same filtered rules);
  PyYAML is a parsing library pinned as dev tooling, scanned by the SCA
  gate with the rest of `requirements.txt`, not a scanner.

## Capabilities

### New Capabilities

- None.

### Modified Capabilities

- `pipeline-contracts`: "Gates run identically without a pipeline" gains
  the local-parity guarantee the fix delivers — a local gate rebuild uses
  only the pinned local tooling (the mise interpreter and the virtualenv's
  pinned dependencies), never an ad-hoc install.

## Impact

- `ci/semgrep-rules.sh`: 149 lines of bash plus heredoc → the thin uniform
  wrapper (9 lines).
- `ci/gates/semgrep_rules.py`: new module (the fetch layer and the filter).
- `requirements.txt`: `PyYAML` exact pin; `ci/semgrep-rules.list`,
  `ci/run-sast.sh`, the hooks, and every provider YAML file are untouched.
- `test/gates/test_semgrep_rules.py`: new hermetic suite; the existing
  `test_sast.py` sandbox stub of `ci/semgrep-rules.sh` stays valid (the
  stdout contract is preserved).
- `README.md`: the rules-prefetch and Python-bootstrap sections.
- No image, job-topology, or hook change. Compatible with the in-flight
  `orchestrate-gates-in-python` change: no file overlaps (that change keeps
  the `rules=$(ci/semgrep-rules.sh)` call site it inherits).

## Out of Scope

- `ci/vuln-db.sh`, `ci/grype-db.sh`, `ci/run-sign.sh` stay shell: their job
  images (the pinned Trivy and Alpine images) carry no `python3` (measured),
  and each is already minimal and hermetically tested.
- No change to the CI sast job's `apk add` PyYAML exception (the Semgrep
  image's Python rides the digest-pinned image).
- No rules-list, filter-semantics, cache-layout, or job-topology change.
- No second provider adapter and no keyless/OIDC change.
- Any product/API change — excluded by the project context.
