# Tasks

## 1. Contract helpers

- [x] 1.1 Write the failing unit tests for the shared baseline resolver (empty is absent, all-zero is absent — full scan, a valid abbreviated or full object id passes and is returned, garbage fails naming the key), then implement it in the contracts module; verify `pnpm test:py` is green and `pnpm lint:py` exits 0

## 2. Secrets (the reference gate)

- [x] 2.1 Rewrite the secrets preparation test-first: golden argv asserted against a sandbox ignore file (every entry becomes an exclusion argument; a baseline adds the since-commit flag; the staged flag is baked in; an absent baseline adds no flag; an all-zero baseline adds no flag; an entry containing whitespace fails naming it), then implement `SECRETS_SCAN_ARGS` computation and rewrite `ci/run-secrets.sh` to the uniform shape (`set -f`, word-split, run, exit-code mapping: findings-with-non-blocking-and-report passes, a scan error propagates, a missing report fails closed); rewire `ci/templates/check.yml` (a `variables:` block declaring the diff base on `secrets-prepare`, a bare `ci/run-secrets.sh` script line, comments updated) and make the local entry call the wrapper with no arguments; verify `pnpm test:py` is green with the stubbed-tool argv log matching the computed contract, the bad samples fail (a sandbox without the ignore file fails the preparation naming it and the stub tool log stays empty; a fake secret finding still blocks), and the touched template passes the hook's GitLab CI schema check

## 3. SAST

- [x] 3.1 Extend the SAST preparation test-first (golden argv: the committed config and exclusion, `--error` when blocking, the baseline flag when a baseline resolves, targets from the staged paths with `.` as the default, a path containing whitespace fails naming it), then implement `SAST_SCAN_ARGS` and rewrite `ci/run-sast.sh` (rule-set assembly stays: build it, fail closed on an empty result — its own output — then `set -f` and `exec semgrep --config <rules> $SAST_SCAN_ARGS`; fix the header comment: the rules builder needs curl/tar/sha256sum/python3+PyYAML, git was only ever the baseline script, which no longer runs here); rewire `ci/templates/build.yml` (declared diff base on `sast-prepare`, bare script line) and pass the staged paths into the preparation in the local entry; verify `pnpm test:py` is green with the stubbed-tool argv log, the bad samples fail (a finding fixture blocks the gate; the clean tree passes with no tracked file modified), and the touched template passes the hook's GitLab CI schema check

## 4. Trivy gates

- [x] 4.1 Rewrite the SCA preparation test-first (golden per-pass argv: the verdict pass carries the blocking severity filter and the blocking exit-code flag and nothing else extra; the JSON and SARIF passes carry their output pairs; the VEX pair appears only when configured; the ignore file and skip directories are baked in), then implement the three argv keys and rewrite `ci/run-sca.sh` to the uniform three-pass shape (no input checks, no defaults, no mktemp — the verdict pass's stdout is discarded); verify `pnpm test:py` is green and the bad samples fail (an unknown severity fails the preparation naming it; a blocking HIGH fixture exits non-zero while MEDIUM/LOW only report; a missing SARIF report fails closed)
- [x] 4.2 Same rebalance for the IaC gate (config subcommand, the `*.md` skip inside the argv), including the three-pass wrapper; verify `pnpm test:py` is green and the bad samples fail (a HIGH configuration finding blocks; a missing ignore file fails closed at the preparation)
- [x] 4.3 Same rebalance for the container scan (each pass embeds the composed `<registry path>@<digest>` target; credentials stay in the job environment, prefixed per call), including the three-pass wrapper; verify `pnpm test:py` is green and the bad samples fail (a tag instead of a digest is rejected at the preparation; a blocking image finding exits non-zero; a missing database fails the preparation)

## 5. Buildah gates

- [x] 5.1 Extend the build preparation test-first (the staging reference is composed and carried; the image-path key folds into it), rewrite `ci/run-docker-build.sh` (build, login with the password on stdin, staging push, record the push digest into both artifacts — no format grep of its own), and adjust the tests; verify `pnpm test:py` is green and the consumers' bad sample still fails (a malformed `IMAGE_DIGEST` is rejected by the container-scan preparation naming the key)
- [x] 5.2 Extend the promotion preparation test-first (the staged digest is carried as its own contract value), rewrite `ci/run-docker-promote.sh` (no sed extraction, no format grep; the retained-versus-staged comparison and the evidence writes stay), and adjust the tests; verify `pnpm test:py` is green and the bad samples fail (a promoted digest differing from the staged one fails naming both; a missing or empty evidence report fails the audit naming it)

## 6. Syft and Grype

- [x] 6.1 Extend the sbom preparation test-first (golden catalogue argv: target plus the three documented outputs), then implement it and rewrite `ci/run-sbom.sh` to the uniform shape (credentials reach the tool through its documented environment variables — plumbing, not validation); verify `pnpm test:py` is green and the bad sample fails (missing registry credentials fail the preparation)
- [x] 6.2 Extend the vex preparation test-first (golden matcher argv: the catalogue, the committed VEX pair, the three outputs; the catalogue key folds into the argv), then implement it and rewrite `ci/run-vex.sh` (`GRYPE_DB_AUTO_UPDATE=false` as env plumbing, the published OpenVEX copied byte for byte); verify `pnpm test:py` is green and the bad sample fails (a catalogue naming a different digest is rejected by the preparation)

## 7. Sign driver

- [x] 7.1 Strip only the input block from `ci/run-sign.sh` (contract-value presence, credentials presence, the tool probe), keep the whole single-job sequence and the fetched-bundle in-toto check, and update the header comment to declare the exception; verify `pnpm test:py` is green and the existing bad samples still fail (a tampered digest fails the offline verification; a divergent HIGH/CRITICAL finding fails the sign preparation naming it; the private key appears in no artifact or log)

## 8. Shell library hygiene

- [x] 8.1 Delete the dead Trivy section from `ci/lib.sh` (the severity and skip-dirs defaults and the four trivy helpers) after a repository-wide grep proves zero callers remain, keeping the installer helpers; verify `pnpm test:py`, `pnpm lint:py`, and the repository-wide grep all confirm the removal

## 9. Documentation

- [x] 9.1 Update the README's gate-architecture and contract-rules sections (the preparation computes the complete tool argv; the wrappers hold no validation; the baseline arrives as a declared adapter variable in CI and through the local script in hooks), including the corrected SAST comment rationale; verify every documented command runs as written

## 10. Integration verification

- [x] 10.1 Run the full local surface (`pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py`) on the clean tree and confirm every command exits 0 with real output reported, and that no gate run modified a tracked file (`git status --short` clean)
- [x] 10.2 Exercise the local gate entry end to end: the clean tree passes every gate, each rebalanced gate's deliberately bad sample fails it naming the missing input or finding, and the pre-push baseline substitution still injects `BASELINE_COMMIT` through the local script (local resolution unchanged)

## 11. Adapter simplification (operator decision 2026-12-01)

- [x] 11.1 Amend the adapter rule in the pipeline-contracts delta (an inline `PYTHONPATH=ci` assignment that only makes the gate package importable is not invocation logic), delete the pass-through wrappers (`ci/prepare-*.sh`, `ci/check-digests.sh`), call the gate modules directly in the provider templates, update the build-toolchain delta's digest-guard citation, the README, the `.gitlab-ci.yml` comment and the `ci/semgrep-rules.sh` comment, and adjust the guard's subprocess test; verify `pnpm test:py` and `pnpm lint:py` are green and every touched template passes the hook's GitLab CI schema check

## Workflow follow-up

- Archive the change only after every rebalanced gate has been observed both passing and failing on its deliberate sample (project archive guidance).
- No new pinned version or digest joins the refresh cadence with this change: the existing pins keep their explicit reviewable refresh procedure.
