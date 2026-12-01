# Plan: Python orchestrator for every pipeline gate

Audited state: the `prepare (Python) -> contract dotenv -> wrapper (bash)`
pattern exists for all ten gates, but the balance varies from "nearly there"
(sc-sbom, sc-vex) to "bash does half the work" (secrets, sast). This change
rebalances every gate to one uniform split: the Python preparation is the
single orchestrator; the bash wrapper is a uniform executor that trusts it.

## Goal

Every gate becomes:

- `ci/gates/*.py` (preparation): validates every input, computes every tool
  option, writes the complete tool argv into its contract dotenv.
- `ci/run-*.sh` (wrapper): word-splits the computed argv, runs the tool,
  maps the exit code, records evidence. Nothing else.

## Confirmed design decisions

1. **Python is the single orchestrator.** All validation and all computation
   live in `ci/gates/`. Contracts carry complete, computed argv strings.
2. **Bash holds zero validation.** No contract-key presence checks, no input
   re-validation, no `:-` defaults, no `command -v` tool checks (a missing
   tool under `set -eu` already fails with 127 - fail closed). If a wrapper
   is invoked without a contract, the tool's own usage error fails closed;
   every supported entry path (the CI job chain via dotenv artifact,
   `local.py` via the returned contract values) always provides one.
3. **CI baseline is a declared adapter variable.** On `secrets-prepare` and
   `sast-prepare`:

   ```yaml
   variables:
     BASELINE_COMMIT: $CI_MERGE_REQUEST_DIFF_BASE_SHA
   ```

   Non-MR pipelines resolve no baseline and scan everything. The execution
   jobs' script lines become bare `ci/run-secrets.sh` / `ci/run-sast.sh`
   (the inline `BASELINE_COMMIT="$(ci/baseline-commit.sh)"` substitutions
   disappear from `ci/templates/check.yml` and `ci/templates/build.yml`).
4. **Local baseline keeps `ci/baseline-commit.sh`, unchanged**, still invoked
   inline by lefthook pre-push (`lefthook.yml` lines 48 and 53 stay). The
   orchestrator consumes `BASELINE_COMMIT` from the environment.
5. **`ci/run-sign.sh` is the one documented exception** (design D6: the
   ephemeral key must never cross a job boundary). Its single-job command
   sequence stays. Only its _input_ re-validation is stripped; its
   fresh-output checks (the attestation bundle fetch + DSSE `payloadType`
   check) stay - they validate what the registry just returned, not
   orchestrator inputs.
6. **The verdict mapping stays in bash** wherever the tool's exit code is
   the verdict (kingfisher 200 handling, trivy `--exit-code 1` passes,
   non-empty report requirements). The exit code only exists at execution.

## The uniform wrapper shape

```sh
#!/bin/sh
# <Gate> execution wrapper: consumes the argv the preparation computed.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # argv strings carry glob tokens (*.md,
set -- $GATE_ARGS           #  .semgrep-cache*): no pathname expansion.
exec tool "$@"             # + rc mapping / evidence recording where needed
```

`set -f` is mandatory, not cosmetic: several computed argv values contain
`*` tokens (`--skip-files *.md` for iac, `--skip-dirs .git,...,.semgrep-cache*,...`
for the trivy gates, `--exclude *.md` for sast). Today's unquoted expansions
survive only because no file happens to match those patterns - the rebalance
makes that guarantee explicit.

Also removed everywhere: `mktemp` verdict files (the trivy verdict pass
discards stdout via `>/dev/null`; no trap needed).

## Fail-closed mapping (never weaken a gate)

Every check removed from a wrapper must still exist - most already do, in
the preparation that runs first. The pipeline fails no later than today:

| Removed from wrapper                                               | Still caught where                                                                                                                                                       |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| ignore file missing/unreadable (secrets, sca, iac, container-scan) | prepare `_require_ignore_file` (exists in each module)                                                                                                                   |
| vulnerability db missing (sca, container-scan)                     | prepare `_require_database` (exists)                                                                                                                                     |
| registry credentials missing (build, promote, scan, sbom, sign)    | prepare `_REQUIRED_ENV` / `_require_credentials` (exist)                                                                                                                 |
| Dockerfile missing (build)                                         | prepare Dockerfile check (exists, `docker_build.py`)                                                                                                                     |
| malformed baseline SHA                                             | prepare `require_git_sha` (exists)                                                                                                                                       |
| all-zero baseline                                                  | prepare, NEW shared `resolve_baseline` (build-toolchain spec:548 demands it; it is currently unimplemented - `require_git_sha`'s `[0-9a-f]{7,64}` accepts 40 zeros)      |
| staging push digest not sha256 (build)                             | consumers: `container_scan._scan_target` and `docker_promote.prepare` both `require_sha256_digest("IMAGE_DIGEST", ...)` - fails closed one prepare later, naming the key |
| retained push digest not sha256 (promote)                          | subsumed by the retained-vs-`PROMOTE_STAGED_DIGEST` comparison (garbage never equals a valid digest)                                                                     |
| VEX file missing (trivy gates)                                     | prepare `_vex_file` (exists)                                                                                                                                             |
| contract key absent                                                | by design: the tool's own usage error fails closed (unsupported invocation)                                                                                              |

## Contract keys (target state)

| Gate           | Contract carries                                                                                                                                                                                                                                                        |
| -------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| secrets        | `SECRETS_SCAN_ARGS` (full kingfisher argv: `scan . --no-validate --format sarif --output reports/kingfisher.sarif --exclude <per entry> [--staged \| --since-commit <sha>]`), `SECRETS_BLOCKING`                                                                        |
| sast           | `SAST_SCAN_ARGS` (full semgrep argv **minus** the generated rules `--config`, which the wrapper inserts; includes `--config ci/semgrep/pipeline-images.yml`, `--exclude *.md`, output flags, `[--error]`, `[--baseline-commit <sha>]`, targets or `.`), `SAST_BLOCKING` |
| sca            | `SCA_VERDICT_ARGS`, `SCA_JSON_ARGS`, `SCA_SARIF_ARGS` (per-pass argv)                                                                                                                                                                                                   |
| iac            | `IAC_VERDICT_ARGS`, `IAC_JSON_ARGS`, `IAC_SARIF_ARGS`                                                                                                                                                                                                                   |
| container-scan | `IMAGE_VERDICT_ARGS`, `IMAGE_JSON_ARGS`, `IMAGE_SARIF_ARGS` (target composed as `<path>@<digest>` inside them; replaces `TRIVY_SCAN_TARGET`)                                                                                                                            |
| docker-build   | `BUILD_REGISTRY`, `BUILD_STAGING_REF` (new, replaces the bash composition; `BUILD_IMAGE_PATH` folds into it - single consumer verified)                                                                                                                                 |
| docker-promote | `PROMOTE_REGISTRY`, `PROMOTE_IMAGE_PATH`, `PROMOTE_STAGED_REF`, `PROMOTE_STAGED_DIGEST` (new, replaces the bash sed extraction), `PROMOTE_PUBLISHED_TAG`                                                                                                                |
| sc-sbom        | `SC_REGISTRY`, `SC_TARGET` (kept - the sign driver consumes it), `SC_SBOM_ARGS` (new)                                                                                                                                                                                   |
| sc-vex         | `SC_VEX_FILE` (the wrapper's cp), `SC_VEX_ARGS` (new; `SC_CATALOGUE` folds into it - single consumer verified)                                                                                                                                                          |
| sc-sign        | unchanged (`SC_TARGET`, `SC_REGISTRY`)                                                                                                                                                                                                                                  |

Encoding constraints:

- Single-line dotenv values (existing `write_contract` already rejects line
  breaks).
- Any value that would word-split incorrectly (a `.kingfisherignore` entry
  or semgrep target containing whitespace) fails the preparation with a
  `ContractError` naming it.
- **Evidence layout is frozen**: the computed argv must write the exact same
  report paths as today - `docker_promote.EVIDENCE_REPORTS`, the specs, and
  the promote audit reference them.

## Task groups (dependency order; strict red-green-refactor per task)

Each group ends with the whole suite green. No group defers lint, tests, or
documentation for its own scope. Verify with the pinned pnpm scripts only
(never raw pytest/ruff/etc.).

### Group 1 - shared contract helpers (`ci/gates/contracts.py`)

- Add `resolve_baseline(name, value)`: empty or all-zero -> treated as absent
  (return `None` -> full scan); otherwise `require_git_sha`.
- Tests first: all-zero is absent, empty is absent, valid short/full SHA
  passes, garbage fails naming the key.
- Verify: `pnpm test:py`, `pnpm lint:py`.

### Group 2 - secrets (the reference implementation)

- `secrets.prepare`: consume `BASELINE_COMMIT` via `resolve_baseline`; parse
  `.kingfisherignore` (already validated) into `--exclude <entry>` args;
  bake `--staged` (existing param) or `--since-commit <sha>`; reject entries
  containing whitespace; write `SECRETS_SCAN_ARGS` + `SECRETS_BLOCKING`.
  All-zero baseline -> full scan (no flag).
- `ci/run-secrets.sh`: uniform shape (~12 lines); keep the verdict mapping
  (rc 200 + `SECRETS_BLOCKING=false` + non-empty report -> 0; other rc
  propagates; report missing -> 1).
- `ci/templates/check.yml`: `variables:` block on `secrets-prepare`; the
  secrets job script line becomes `ci/run-secrets.sh`; update the comments.
- `ci/gates/local.py`: `_run_secrets` calls the wrapper with **no arguments**
  (the `--staged` flag flows into `prepare` only).
- Tests: prepare golden argv (sandbox ignore file, baseline, staged,
  all-zero, whitespace-entry rejection); wrapper argv log through the
  kingfisher stub + rc mapping; drop the wrapper-level ignore-file tests
  (now prepare-level).
- Verify: `pnpm test:py`, `pnpm lint:py`.

### Group 3 - sast

- `sast.prepare(repo_root, env, contract_path, paths=())`: `--baseline-commit`
  via `resolve_baseline`; `--error` when blocking; targets from `paths`
  (default `.` when none, which covers CI); a path containing whitespace
  fails closed naming it; write `SAST_SCAN_ARGS` + `SAST_BLOCKING`.
- `ci/run-sast.sh` (~10 lines): `rules=$(ci/semgrep-rules.sh)`; fail if the
  built rule set is missing or empty (validates its own output, not
  orchestrator input); `set -f`; `exec semgrep --config "$rules"
  $SAST_SCAN_ARGS`. Fix the header comment: the rules builder needs
  curl/tar/sha256sum/python3+PyYAML - git was only ever
  `ci/baseline-commit.sh`, which no longer runs in this job.
- `ci/templates/build.yml`: `variables:` block on `sast-prepare`; the sast
  job script line becomes `ci/run-sast.sh`.
- `local.py`: `_run_sast` passes paths into `prepare`; the wrapper is called
  with no arguments.
- Tests: as in Group 2 (semgrep stub logs `--baseline-commit`, `--error`,
  targets).

### Group 4 - trivy trio (sca, iac, container-scan)

- Each prepare: keep the existing validations (db, ignore file, severity vs
  `_KNOWN_SEVERITIES`, VEX, credentials, target composition) and compute
  the three per-pass argv keys. The verdict pass carries
  `--severity <sev> --exit-code 1` and its stdout is discarded by the
  wrapper (`>/dev/null`); the JSON and SARIF passes carry their
  `--format`/`--output`. The image gate embeds `<path>@<digest>` in each
  argv. Credentials stay in the job environment: the wrapper prefixes
  `TRIVY_USERNAME`/`TRIVY_PASSWORD` on each trivy call (env plumbing, not
  validation). The final blocking message names the gate and report; it no
  longer interpolates the severity (the value lives in the argv).
- Wrappers: uniform three-pass shape (~15 lines); rc mapping stays (0 clean,
  1 blocking, anything else a scan error); the SARIF pass must leave a
  non-empty report.
- Tests: golden per-pass argv (severity only in the verdict pass,
  conditional `--vex`, `--skip-files *.md` for iac, `--skip-dirs` for
  sca/iac, composed target for the image scan); wrapper pass order and rc
  mapping through the trivy stub.
- Verify per gate: `pnpm test:py`, `pnpm lint:py`.

### Group 5 - buildah duo

- `docker_build.prepare`: add `BUILD_STAGING_REF = f"{image_path}:staging"`;
  drop `BUILD_IMAGE_PATH` (its only consumer was the bash composition).
- `ci/run-docker-build.sh` (~15 lines): `buildah build -t
  "$BUILD_STAGING_REF" -f Dockerfile .`; login with the password on stdin;
  `buildah push --digestfile` to `docker://$BUILD_STAGING_REF`; record
  `reports/image-digest.txt` + `reports/image.env` from the push result.
  The digest grep is dropped (see the fail-closed table).
- `docker_promote.prepare`: add `PROMOTE_STAGED_DIGEST` (the digest already
  validated inside `PROMOTE_STAGED_REF`).
- `ci/run-docker-promote.sh` (~20 lines): no sed extraction, no digest grep;
  keep the retained-vs-`PROMOTE_STAGED_DIGEST` comparison (runtime
  cross-check of fresh output) and the evidence writes
  (`reports/pushed-image-digest.txt`, `reports/pushed-image.env`, written
  whenever the registry retained a digest).
- Tests: adjust the existing build/promote gate tests to the new keys and
  shapes.

### Group 6 - syft / grype

- `supply_chain.prepare_sbom`: add `SC_SBOM_ARGS` = target + the three `-o`
  outputs; keep `SC_REGISTRY` and `SC_TARGET`.
- `ci/run-sbom.sh` (~6 lines): `set -f`; `exec env
  SYFT_REGISTRY_AUTH_AUTHORITY="$SC_REGISTRY"
  SYFT_REGISTRY_AUTH_USERNAME="$CI_REGISTRY_USER"
  SYFT_REGISTRY_AUTH_PASSWORD="$CI_REGISTRY_PASSWORD" syft $SC_SBOM_ARGS`.
- `supply_chain.prepare_vex`: add `SC_VEX_ARGS` = `sbom:<catalogue> --vex
  <file> -o json=reports/grype.json -o cyclonedx-json=reports/grype.cdx.json
  -o sarif=reports/grype.sarif`; keep `SC_VEX_FILE`; `SC_CATALOGUE` folds in.
- `ci/run-vex.sh` (~8 lines): `set -f`; `GRYPE_DB_AUTO_UPDATE=false grype
  $SC_VEX_ARGS`; `cp "$SC_VEX_FILE" reports/vex.openvex.json`.
- Tests: golden argv; wrapper through the stubs.

### Group 7 - sign driver

- `ci/run-sign.sh`: strip only the input block (`SC_TARGET`/`SC_REGISTRY`
  presence, credentials presence, `command -v cosign`). Keep the whole
  sequence (login, keygen, three attestations, sign, two verifies) and the
  bundle-fetch `payloadType` check. Update the header comment to declare
  this exception explicitly.
- No contract change (`prepare_sign` untouched).

### Group 8 - `ci/lib.sh` hygiene

- Delete the dead Trivy section: `TRIVY_BLOCKING_SEVERITY`,
  `TRIVY_SKIP_DIRS`, `trivy_ignore_file`, `trivy_vex_args`, `trivy_verdict`,
  `trivy_require_report` - zero callers after Groups 2-4 (the trivy wrappers
  never sourced them; they duplicated them inline; the Python modules ported
  them). Verify with grep before deleting.
- Keep `require_cmd`, `require_digest`, `image_for`, `tool_version`
  (consumed by the installers and `ci/semgrep-rules.sh`).

### Group 9 - spec deltas (OpenSpec change artifacts)

Capture through the OpenSpec flow (scaffold with `openspec new change`
before implementing). Deltas:

- `build-toolchain` "Diff-scoped baseline in the pipeline" (spec:529-550):
  the CI baseline comes from the adapter-declared platform variable; the
  "Trunk checkout uses the merge base" scenario is replaced - non-MR
  pipelines scan the full history/tree (today's trunk merge-base resolves
  to HEAD itself, i.e. an empty diff, so this is a coverage fix, not a
  regression); `ci/baseline-commit.sh` is repositioned as the local (hooks)
  resolver; the all-zero scenario becomes implemented.
- `build-toolchain` "Missing ignore file fails closed" (spec:330): reword -
  the preparation fails closed before the tool job runs (the existing
  "Preparation failure blocks the gate" scenario carries it).
- `pipeline-contracts` "Tools execute through shared one-line wrappers"
  (spec:63-74): "Adapter holds no invocation logic" becomes literally true;
  add a scenario asserting the wrapper holds no validation of its own
  (word-splits the computed argv, maps the exit code).
- "Push hook gate" (names `ci/baseline-commit.sh` for local): still
  accurate; no delta.
- "Scanner reports" / report paths: unchanged; no delta.

### Group 10 - full verification

- `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`,
  `pnpm test:py` - all green; report real output.
- Gate failure proofs (repo rule: every security-gate task verified failing
  on a deliberate sample, not only passing on clean code): missing
  `.kingfisherignore` fails the preparation naming it; unknown severity
  fails; all-zero baseline yields a full scan; a blocking finding exits
  non-zero; a missing report fails closed.

## Out of scope

- No new tool, image, or provider (the GitHub Actions port stays a future
  validation of the adapter claim; this change makes it cheaper).
- `ci/semgrep-rules.sh` internals (network prefetch, TTL cache) - a bash
  prefetch by design; only the misleading `run-sast.sh` comment changes.
- `ci/run-sign.sh` restructuring: keygen (`od /dev/urandom`) and the command
  sequence stay.
- Report paths and `docker_promote.EVIDENCE_REPORTS` - frozen.
- lefthook pre-push inline `BASELINE_COMMIT` substitution - kept (local
  wiring, outside the provider-portability surface).
- The installers, `ci/vuln-db.sh`, `ci/grype-db.sh`, `ci/check-digests.sh`,
  `ci/baseline-commit.sh` - untouched.

## Constraints (repo rules)

- Strict TDD: failing test, minimal implementation, refactor. No production
  code without a failing test.
- Only the pnpm scripts; never call tsc/biome/vitest/pytest/ruff directly.
- Tests hermetic: stubs on PATH (the existing `test/gates/` sandbox
  pattern), no network, no clock.
- Never weaken a check to get green: the fail-closed mapping table above
  must hold at every group boundary.
- English for all code, comments, commits, and artifacts.
- Never bypass hooks; never `--no-verify`.
