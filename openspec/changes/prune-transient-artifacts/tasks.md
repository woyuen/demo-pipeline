# Tasks

## 1. Classification source and the GitLab expiration window

- [ ] 1.1 Red — extend `test/gates/test_adapter_wiring.py` with the retention conformance checks: every artifact-publishing job in `ci/templates/*.yml` is classified in `ci/transient-artifacts.list`, transient blocks carry `expire_in: 1 hour`, evidence blocks carry none, and deliberately bad samples (an evidence job listed transient, a transient job missing its window, an unclassified job) fail the check by name. Verify red with `pnpm test:py` (fails today: no classification file, no `expire_in` anywhere).
- [ ] 1.2 Green — create `ci/transient-artifacts.list` (one line per transient identity: the GitHub upload name and its GitLab job, `-` where a provider has no counterpart) and add `expire_in: 1 hour` to the seven transient artifact blocks in `ci/templates/check.yml`, `build.yml`, and `secure.yml` (`secrets-prepare`, `iac-prepare`, `sast-prepare`, `sca-prepare`, `cbom-merge-prepare`, `supply-chain-vex-prepare`, `supply-chain-sign-prepare`). Verify `pnpm test:py` is green.
- [ ] 1.3 Document the GitLab retention policy in the README: the two classes, the one-hour window with its measured basis (the ~10-15 minute green run of 2026-12-09) and the revisit condition (a pipeline consistently exceeding ~45 minutes), and the recommended operator action to enable the project's keep-latest-successful-pipeline artifacts setting. Verify the README states the same values the wiring test enforces.

## 2. GitHub one-day fallback retention

- [ ] 2.1 Red — extend `test/gates/test_github_adapter_wiring.py`: every named upload in `.github/workflows/*.yml` is classified in `ci/transient-artifacts.list`, transient uploads carry `retention-days: 1`, evidence uploads carry none, and deliberately bad samples (an evidence upload marked transient, a transient upload missing its retention) fail by name. Verify red with `pnpm test:py` (fails today: the contract and `cbom-merged` uploads declare no retention).
- [ ] 2.2 Green — add `retention-days: 1` to every transient upload step: the seven contract uploads in both their standalone workflows and the secure workflow's in-run twins, and the pre-validation `cbom-merged` upload (`grype-db` already declares it). Verify `pnpm test:py` is green.
- [ ] 2.3 Document the GitHub fallback in the README: the one-day platform floor and why the cleanup runs beside it. Verify the stated value matches the enforced `retention-days: 1`.

## 3. The cleanup workflow and its wrapper

- [ ] 3.1 Red — add `test/gates/test_github_cleanup_wiring.py`: the cleanup workflow declares `on.workflow_run` over exactly the four stage workflows with `types: [completed]`, job-level `actions: write` as its only permission, and every action pinned by full SHA; its deletion list equals `ci/transient-artifacts.list`; the wrapper `ci/run-cleanup.sh` fails closed naming each missing input (the triggering run id, the API base, the token variable, the classification file, the `gh` client), and with a stubbed `gh` on `PATH` and no network it deletes exactly the listed names of the triggering run — the stubbed listing also returns evidence artifacts and the wrapper must leave them untouched. Verify red with `pnpm test:py` (no cleanup workflow, no wrapper).
- [ ] 3.2 Green — create `ci/run-cleanup.sh` (fail-closed guards, the committed list as its only deletion list, listing and deleting through `gh api` with the token in the environment only) and `.github/workflows/cleanup.yml` (the four-workflow trigger, the job-scoped permission, a single step calling the wrapper). Verify `pnpm test:py` is green.
- [ ] 3.3 Document the cleanup in the README: the trigger and least-privilege shape, the `gh` client as a tracking dependency (the PyYAML apk precedent — runner-provided, not digest-pinnable), and the standing act limitation that `workflow_run` never fires under the local emulation. Verify the README states the four-workflow trigger and the act limitation, and `pnpm test:py` stays green.

## 4. The verification key published to the registry

- [ ] 4.1 Red — extend `test/gates/test_docker_promote.py`: the stubbed regctl records, before the copy, a key-artifact push whose subject is the staged digest with the audited `reports/cosign.pub` as content, then a fetch-back compared byte for byte; failure samples (a failed push, a missing or empty fetched key, differing bytes) exit non-zero naming the cause with zero copy calls recorded, and the happy path reaches the copy and the retained-digest check unchanged. Verify red with `pnpm test:py` (the current wrapper pushes no key).
- [ ] 4.2 Verify the exact regctl artifact-push subcommand and flags against the pinned 0.12.0 release sources (the same source-level verification the promotion's existing three calls received) and record the finding. Verify the wrapper's comments name the verified subcommand and the release it was verified against.
- [ ] 4.3 Green — extend `ci/run-docker-promote.sh`: after the evidence audit and before the copy, push `reports/cosign.pub` as an OCI artifact with the staged digest as subject using regctl and the job's existing per-job credentials, fetch it back, and fail closed naming any mismatch, so no `<commit SHA>` tag is published without its verification key in the registry. Verify `pnpm test:py` is green, including the zero-copy-after-failure samples.
- [ ] 4.4 Document the key publication in the README: the subject linkage to the digest, the fresh-output check, and the retrieval command a third party runs to verify the registry's attestations after the CI artifacts expire. Verify the documented retrieval command matches the subcommand verified in 4.2.

## 5. Integration sweep

- [ ] 5.1 Run the complete gate set and report the real output: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and `pnpm test:py`. Verify every command exits 0 with the new suites included.

## Workflow follow-up

- First real run (the measured-facts pattern): record the GitLab expiry visible on a later re-download attempt, the cleanup firing after each stage workflow on success and on a deliberate failure with the evidence artifacts intact, the `gh`-based deletion succeeding with the job-scoped token, and the key artifact retrievable from both registries by digest subject — each in the wrapper or workflow comments and the README.
- Confirm the GitLab project's keep-latest-successful-pipeline artifacts setting is enabled (operator action, the README's recommendation).
- Archive the change after review, confirming every conformance check has been observed failing on its deliberate bad sample before the archive.
