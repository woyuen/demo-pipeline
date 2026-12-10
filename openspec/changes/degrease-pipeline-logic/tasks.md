# Tasks

## 1. Dead code and stale references (behavior unchanged)

- [ ] 1.1 Remove the three caller-less helpers from `ci/lib.sh` (`require_cmd`, `require_digest`, `image_for`) — superseded by `gates.check_digests` and the repository-owned Semgrep rule. Verify: `pnpm test:py` green (the residual-shell and wiring suites are the callers' census) and `pnpm lint:py`.
- [ ] 1.2 Remove the argv forwarding in `ci/gates/local.py` for the four wrappers that accept no arguments (`run-sca.sh`, `run-iac.sh`, `run-docker-build.sh`, `run-docker-promote.sh`). Verify: `pnpm test:py` green and `grep -n 'run-sca.sh", \*' ci/gates/local.py` finds no forwarding.
- [ ] 1.3 Delete `.shellspec` and `docs/plans/` (the shellspec config points at a `spec/` that no longer exists; the two planning documents are superseded by `openspec/changes/archive/` and cite removed scripts). Verify: `git status --short` shows only the deletions, `pnpm lint` and `pnpm test:py` green.
- [ ] 1.4 Correct the seven stale references: `ci/baseline-commit.sh:3` (names `ci/sast.sh`/`ci/secrets.sh`), `Dockerfile:6` and `ci/tool-images.env:3` (name `ci/check-digests.sh`), `README:85` (names `github/codeql-action/upload-sarif`, which no workflow uses — the SARIF travels as the named artifact `semgrep-sarif`), `.kingfisherignore:1` (names `ci/secrets.sh`), `.trivyignore:1` (names `ci/sca.sh`/`ci/iac.sh` and claims two Trivy gates), `.semgrepignore:1-3` (names never-committed `semgrep/tests/` fixtures). Verify: `grep -rn "ci/sast.sh\|ci/secrets.sh\|ci/check-digests.sh\|codeql\|semgrep/tests" ci/ README.md Dockerfile .kingfisherignore .trivyignore .semgrepignore` finds no stale hit and `pnpm lint` green.

## 2. IaC gate: remove the dead JSON pass

- [ ] 2.1 Red: rewrite the IaC contract expectations in `test/gates/test_iac.py` — no `IAC_JSON_ARGS` key, the wrapper stub log shows exactly two trivy invocations, and the sample asserting the JSON path is never written fails against the current three-pass code. Verify: `pnpm test:py` reports the new samples red.
- [ ] 2.2 Green: drop the JSON pass from `ci/run-iac.sh` and `IAC_JSON_ARGS` from `ci/gates/iac.py` (the verdict pass and the SARIF pass remain, exit-code mapping unchanged). Verify: `pnpm test:py` green, and the blocking behavior is still proven by the existing deliberately-misconfigured Dockerfile sample (the gate fails on it, exit non-zero, SARIF written).
- [ ] 2.3 Documentation for this scope: `README.md` drops `reports/trivy-iac.json` from the gate's report list (line ~382). Verify: `pnpm lint` green and `grep -n "trivy-iac.json" README.md` finds nothing.

## 3. Prefetch contract (GitLab side; the GitHub side rides the follow-up change)

- [ ] 3.1 Red: add the fail-closed samples — `test/gates/test_residual_shell.py` asserts `ci/grype-db.sh` writes `reports/grype-db-ok.env` only after the verified database (a stamp-only or empty cache publishes no contract); `test_sca.py` and `test_supply_vex.py` assert the preparations fail closed on a missing and on a malformed contract, naming it, before any tool runs. Verify: `pnpm test:py` reports the new samples red.
- [ ] 3.2 Green: add the shared contract-validation helper to `ci/gates/contracts.py` (one authority for the duplicated database check); `ci/gates/sca.py` and the vex mode of `ci/gates/supply_chain.py` validate the contract instead of the database bytes; `ci/grype-db.sh` writes the contract beside its existing verification. Verify: `pnpm test:py` green, including a deliberately bad sample where the contract exists but the prefetch produced no database.
- [ ] 3.3 Adapter wiring: the GitLab `grype-db` job publishes the contract dotenv artifact (`expire_in: 1 hour`); `sca-prepare` and `supply-chain-vex-prepare` drop their pull-only `grype-db` cache declarations; `ci/transient-artifacts.list` gains the GitLab-only line (`- grype-db transient`); the wiring suite asserts the new declaration and classification. Verify: `pnpm test:py` green, and the wiring suite fails on a deliberately misclassified sample (the existing bad-sample harness).
- [ ] 3.4 Documentation for this scope: `README.md`'s prefetch and preparation sections name the contract, the saved cache restores, and the classification line. Verify: `pnpm lint` green.

## 4. Rule-set cache and the mandatory pin

- [ ] 4.1 Red: rewrite the rules-config samples in `test/gates/test_semgrep_rules.py` — `RulesConfig.load` fails closed on a missing `SEMGREP_RULES_SHA`; the floating-pin TTL/stamp tests are replaced by mandatory-sha samples; `test_sast.py`'s duplicated-validation samples collapse to delegation samples (the preparation fails through the loader's message). Verify: `pnpm test:py` reports the new samples red.
- [ ] 4.2 Green: delete the floating-pin machinery from `ci/gates/semgrep_rules.py` (`TTL_DAYS`, `_stamp_sha`, `api_url`, the metadata-fetch path, the stamp writes); the sha is mandatory; `ci/gates/sast.py` delegates to `RulesConfig.load` (one owner of the file's parsing). Verify: `pnpm test:py` green and `pnpm lint:py` green.
- [ ] 4.3 Adapter wiring: the GitLab `sast` job gains the cache entry keyed on `ci/semgrep-rules.list` (path `.semgrep-cache/`, pull-push); the wiring suite asserts the declaration and fails on a deliberately missing one. Verify: `pnpm test:py` green.
- [ ] 4.4 Documentation for this scope: `ci/semgrep-rules.list`'s comment states the sha is mandatory (no floating option); `README.md` drops the 3-day window and the floating-refresh procedure (lines ~103-106, ~1507-1508). Verify: `pnpm lint` green and `grep -n "3 days\|floating" README.md ci/semgrep-rules.list` finds no floating-pin claim.

## 5. Shared-kernel refactorings (Python; behavior unchanged, tests stay green)

- [ ] 5.1 Add `require_vex_file` to `ci/gates/contracts.py` and delegate the three identical checks (`sca.py`, `supply_chain.py` vex and sign modes); `test_contracts.py` gains the helper's bad samples (missing file, unreadable file) red-first, then the three modules' VEX samples assert the shared message. Verify: `pnpm test:py` green.
- [ ] 5.2 Add `run_preparation` to `ci/gates/contracts.py` and delegate the five copied CLI `main()` blocks (`sast`, `secrets`, `sca`, `iac`; `supply_chain` keeps its mode dispatch and reuses the error mapping); each module's exit-1 fail-closed sample stays green unchanged. Verify: `pnpm test:py` green and `PYTHONPATH=ci python3 -m gates.iac` on a sandboxed bad input still prints `iac: …` and exits 1.
- [ ] 5.3 Collapse `ci/gates/local.py`'s six runners and if-chain into a table (after 1.2 removed the dead argv); the hooks' invocations (`secrets --staged`, `sast {staged_files}`) keep their exact shapes. Verify: `pnpm test:py` green and `mise exec -- python3 ci/gates/local.py` prints the same usage line.
- [ ] 5.4 Consolidate the byte-identical sandbox helpers of the supply-chain test trio into `test/gates/conftest.py` (identical helpers only; per-gate tailored helpers stay per file). Verify: `pnpm test:py` green with the same test count.

## 6. Shell refactorings and scope normalization

- [ ] 6.1 Red: `test/gates/test_residual_shell.py` gains tamper samples against the shared helper (a cached asset with a tampered digest fails closed naming the tool). Green: add `committed_release_asset` to `ci/lib.sh` and delegate `ci/install-regctl.sh` and `ci/install-cyclonedx-cli.sh` (one audit site for the committed-digest verification). Verify: `pnpm test:py` green.
- [ ] 6.2 Refactor `ci/grype-db.sh`'s duplicated database-presence probe into a local function, and normalize `iac.py`'s `_SKIP_DIRS` to the tuple shape `sca.py` uses (the computed argv stays byte-identical). Verify: `pnpm test:py` green — `test_iac.py`'s argv assertion unchanged proves the byte-identity.
- [ ] 6.3 Invert `.dockerignore` to a whitelist (`*` plus the seven entries the Dockerfile copies). Verify: `pnpm ci:local docker-build` builds and stages into the local registry (the real wrapper through the local emulation).

## 7. The hook's SAST scan skips staged prose

- [ ] 7.1 Red: the local-entry suite gains the samples — a staged set whose paths are all prose exits 0 without running the tool, naming that nothing scannable was staged; a mixed staged set passes only the scannable paths into the computed scan argv; a call with no paths still scans the whole tree. Verify: `pnpm test:py` reports the new samples red.
- [ ] 7.2 Green: `ci/gates/local.py`'s sast entry filters prose from the staged paths and exits 0 naming an empty scannable set; the preparation and the wrapper are untouched (the CI path, which passes no paths, is unchanged). Verify: `pnpm test:py` green, and the deliberately bad sample — prose carrying the lockfile rule's bare-install text, staged through the local entry — no longer reaches the tool.

## 8. Integration checks only

- [ ] 8.1 Run the full pinned command surface and report the real output: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py` — all green.
- [ ] 8.2 Observe the two wiring changes live through the local GitLab emulation: `pnpm ci:local grype-db sast-prepare` — the prefetch publishes the contract artifact and the rules cache entry is reused on the second run.
