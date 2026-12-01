# Proposal

## Why

The Python migration (2026-11-29) moved every gate's input validation into
`ci/gates/` but stopped halfway: preparations validate inputs yet write only
loose values into their contracts, so the execution wrappers still
re-validate the same inputs in a second language, re-default policy inline
(blocking severity, skip directories), assemble tool arguments in shell, and
in places compute outright — the secrets wrapper parses the committed ignore
file, the promotion wrapper re-extracts the staged digest with `sed`. The
diff-scan baseline is resolved by an inline command substitution in the
provider YAML, the one remaining invocation logic the adapter forbids
itself, duplicated across two templates and two hook lines. Meanwhile the
Trivy policy lives in three copies (a dead `ci/lib.sh` section, inline
wrapper defaults, Python ports) — every copy a future divergence. This
change finishes the migration: the preparation becomes the single
orchestrator that computes the complete tool argv, and the wrappers become
uniform, validation-free executors that trust it.

## What Changes

- **Preparations compute the complete tool argv.** Each `ci/gates/*.py`
  preparation keeps its fail-closed validation and additionally computes
  every tool option from its validated inputs, writing the finished
  argument strings into the contract (`SECRETS_SCAN_ARGS`, per-pass Trivy
  argv, `BUILD_STAGING_REF`, `PROMOTE_STAGED_DIGEST`, `SC_SBOM_ARGS`,
  `SC_VEX_ARGS`). Values that cannot be encoded as single-line argv (an
  ignore-file entry or target path containing whitespace) fail the
  preparation, naming the offender.
- **Wrappers hold zero validation.** Every `ci/run-*.sh` drops its
  contract-key checks, input re-validation, `:-` defaults, `command -v`
  probes, and `mktemp` verdict files. The uniform shape: `set -f`
  (mandatory — argv strings carry glob tokens such as `*.md` and
  `.semgrep-cache*` that pathname expansion would corrupt), word-split the
  computed argv, run the tool, map the exit code, record evidence. A
  missing tool still fails closed (`set -eu` exits 127); a wrapper invoked
  without a contract fails on the tool's own usage error.
- **The CI baseline becomes a declared adapter variable.**
  `secrets-prepare` and `sast-prepare` receive
  `BASELINE_COMMIT: $CI_MERGE_REQUEST_DIFF_BASE_SHA` through `variables:`;
  the execution jobs' script lines become bare wrapper calls.
  Non-merge-request pipelines resolve no baseline and scan everything.
- **`ci/baseline-commit.sh` survives as the local (hooks) resolver only**,
  unchanged: lefthook pre-push keeps injecting `BASELINE_COMMIT` inline.
- **Non-MR pipelines scan the full history/tree.** Today's trunk merge-base
  resolves to `HEAD` itself — an empty diff scanned as a pass — so this is
  a coverage fix, not a regression, and it needs a spec delta.
- **The all-zero baseline guard is finally implemented.** The
  build-toolchain scenario "All-zero commit id is never a baseline" exists
  in the spec but no code enforces it (`require_git_sha` accepts 40 zeros);
  a shared `resolve_baseline` now treats empty and all-zero as absent
  (full scan).
- **The buildah wrappers stop re-deriving Python's work**: the staging
  reference and the staged digest are computed by their preparations; the
  push-digest format greps disappear, subsumed by the consumers that
  already validate `IMAGE_DIGEST` and by the retained-vs-staged comparison.
- **The sign driver keeps its single-job command sequence** (the ephemeral
  key must never cross a job boundary — design D6 of the archived
  migration): only its input re-validation is stripped; its fresh-output
  checks stay, now declared as the exception they always were.
- **`ci/lib.sh` loses its dead Trivy section** (`TRIVY_BLOCKING_SEVERITY`,
  `TRIVY_SKIP_DIRS`, and four helpers with zero callers); the installer
  helpers stay.
- **The pass-through preparation wrappers disappear** (operator decision
  2026-12-01): the ten `ci/prepare-*.sh` scripts and `ci/check-digests.sh`
  were uniform five-line plumbing (resolve `ci/`, set `PYTHONPATH`, exec the
  module); the adapter now states the same call inline —
  `PYTHONPATH=ci python3 -m gates.<module>` — an environment assignment that
  only makes the gate package importable, which is not invocation logic.
  Wrappers with real logic (every `ci/run-*.sh`, `ci/semgrep-rules.sh`, the
  installers, the database prefetches, `ci/baseline-commit.sh`) stay.
- **No BREAKING**: no public API route changes. No new security scanner is
  introduced — the existing tools keep producing exactly the artifacts they
  produce today (Kingfisher/Semgrep/Trivy SARIF, Syft SBOM in SPDX and
  CycloneDX, the OpenVEX document, Cosign attestations and signature), at
  the same report paths; the evidence layout is frozen.

## Capabilities

### New Capabilities

- None.

### Modified Capabilities

- `pipeline-contracts`: the preparation requirement extends from "writes
  the validated values" to "computes the complete tool argv"; the
  one-line-wrapper requirement gains the wrapper-holds-no-validation rule
  (word-split the computed argv, run, map the exit code).
- `build-toolchain`: the diff-scoped baseline requirement is replaced
  ("Diff-scoped baseline in the pipeline" → "Diff-scoped baseline from the
  platform diff base") — the CI baseline comes from the adapter-declared
  platform variable, a non-MR pipeline scans everything, and the all-zero
  scenario becomes implemented; "Missing ignore file fails closed" now
  names the preparation as the fail point before the tool job runs;
  "Implemented gate jobs" names the preparation jobs as the only
  `BASELINE_COMMIT` recipients.

## Impact

- `ci/gates/`: `contracts.py` (new `resolve_baseline`), every per-gate
  preparation module (argv computation), `local.py` (scope selection flows
  into the preparations; wrappers are called without arguments).
- `ci/run-*.sh`: all ten wrappers reduced to the uniform executor shape.
- `ci/templates/check.yml`, `ci/templates/build.yml`: `variables:` blocks
  on the two prepare jobs; bare wrapper script lines; comment updates
  (including the misleading "needs git" note on the SAST wrapper — git was
  only ever `baseline-commit.sh`, which no longer runs there). The
  preparation jobs and the digest guard call their gate modules directly
  (`PYTHONPATH=ci python3 -m gates.<module>`); the pass-through wrappers
  (`ci/prepare-*.sh`, `ci/check-digests.sh`) are deleted.
- `ci/lib.sh`: dead Trivy section removed; `ci/baseline-commit.sh`
  untouched, local-only.
- `test/gates/`: prepare tests gain golden-argv and all-zero coverage;
  wrapper tests keep only argv-consumption and exit-code mapping; the
  re-validation tests move to the preparation level.
- `README.md`: the contract-rules and gate-architecture sections reflect
  the orchestrator/wrapper split.
- No application code, dependency, pnpm script, pinned image, or tool
  version changes; `docker_promote.EVIDENCE_REPORTS` and every report path
  are untouched.

## Out of Scope

- No second provider adapter (GitHub Actions): the boundary stays
  provider-agnostic, but only GitLab is wired — this change makes the
  future adapter cheaper, it does not build it.
- `ci/semgrep-rules.sh` internals (network prefetch, TTL cache) — a shell
  prefetch by design; only the misleading wrapper comment changes.
- `ci/run-sign.sh` restructuring: keygen (`od /dev/urandom`) and the
  command sequence stay as the documented exception.
- Report paths and the promotion evidence audit: frozen.
- The lefthook pre-push inline `BASELINE_COMMIT` substitution: kept (local
  tool wiring, outside the provider-portability surface).
- The installers, `ci/vuln-db.sh`, `ci/grype-db.sh`,
  `ci/baseline-commit.sh`: untouched.
- Any product/API change — excluded by the project context.
