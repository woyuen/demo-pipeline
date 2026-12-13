# Tasks

## 1. Committed-digest acquisition for the release-asset tools

- [x] 1.1 Red: extend the hermetic installer tests with a negative case proving `ci/common/tools/install-grype.sh` rejects a stubbed release asset whose bytes do not match a committed `GRYPE_SHA256` entry (today the installer verifies against the stubbed publisher checksums file instead, so the wrong bytes pass and the new test fails). Verify the red with `pnpm test:py`, then implement: add `GRYPE_SHA256` to `ci/common/tools/tool-versions.list` and switch the installer to `committed_release_asset`. Verify green with `pnpm test:py`, including the deliberately bad sample.
- [x] 1.2 Red-then-green the same increment for `ci/common/tools/install-syft.sh` (`SYFT_SHA256`): the hermetic negative test rejects a mismatched stubbed asset before the switch, passes after. Verify with `pnpm test:py`.
- [x] 1.3 Red-then-green the same increment for `ci/common/tools/install-cosign.sh` (`COSIGN_SHA256`), including the mismatch case. Verify with `pnpm test:py`.
- [x] 1.4 Red-then-green the same increment for `ci/common/tools/install-cbom.sh` (`CDXGEN_CBOM_SHA256`), including the mismatch case. Verify with `pnpm test:py`.
- [x] 1.5 Delete `cached_release_asset` from `ci/common/tools/lib.sh` (no caller remains) and remove or rewrite its dedicated hermetic tests, keeping the committed-digest path's negative cases. Verify with `pnpm lint:py`, `pnpm test:py`, and a search showing no remaining caller of the deleted helper.
- [x] 1.6 Record the four real asset digests: resolve each pinned release's published checksums file out of band (review time), extract the matching asset's sha256, and commit the values beside their versions in `ci/common/tools/tool-versions.list`, extending the file's header comment with the bump-both refresh procedure. Verify the recorded values match the committed-digest format the hermetic tests validate and `pnpm test:py` stays green.
- [x] 1.7 Document the extended refresh procedure in `README.md` ("Refreshing a pinned image digest" and the tool-pinning sections): the four new asset digests, the out-of-band resolution step, and that a version bump is a digest bump. Verify the documented entries name the exact `tool-versions.list` keys committed in 1.6.

## 2. Byte-level pin for the SAST rules tarball

- [x] 2.1 Red: extend the hermetic rules-builder tests with negative cases — a stubbed fetched tarball whose sha256 differs from the `SEMGREP_RULES_SHA256` recorded in a fixture rules configuration fails closed naming the pin, extracts nothing, and stamps no cache entry; a configuration with no `SEMGREP_RULES_SHA256` fails the load. Today the builder records the digest without comparing, so both tests fail. Verify the red with `pnpm test:py`.
- [x] 2.2 Green: make `SEMGREP_RULES_SHA256` a mandatory field of the rules configuration and compare the fetched tarball's digest against it in `ci/common/gates/semgrep_rules.py`, failing closed and naming the pin. Verify green with `pnpm test:py`, including the deliberately mismatched sample from 2.1.
- [x] 2.3 Record the real tarball digest: fetch the pinned revision's tarball once out of band, compute its sha256, and commit it as `SEMGREP_RULES_SHA256` in `ci/common/semgrep/semgrep-rules.list`, extending the file's header comment (revision sha and tarball digest move together). Verify with `pnpm test:py` and note in `README.md`'s refresh section that the rules pin refreshes the same way.

## 3. The typecheck gate in both adapters

- [x] 3.1 Red: extend both adapter wiring suites so the `lint` job's command set requires `pnpm typecheck` beside `pnpm lint` on each adapter (the parity refuses its absence on either side). Verify the red with `pnpm test:py`.
- [x] 3.2 Green on GitLab: add `pnpm typecheck` as the second script line of the `lint` job in `ci/gitlab/check.yml`. Verify with `pnpm test:py` (the GitLab wiring suite parses the adapter) and the pre-commit `gitlab-ci-schema` hook on commit.
- [x] 3.3 Green on GitHub: add the type-check `Run` step (`pnpm typecheck`) to the `lint` job in `.github/workflows/analysis.yml` (the job's existing `contents: read` grant covers it; the grants map is unchanged). Verify with `pnpm test:py` (the GitHub wiring suite parses the adapter).
- [x] 3.4 Verify the gate blocks on a deliberately bad sample: introduce a type error in a test source, confirm `pnpm typecheck` exits non-zero (the lint job's exact command surface), remove the error, and confirm the exit returns to 0. Verify with `pnpm typecheck` in both states.

## 4. Hermetic tests for the untested gate-infrastructure wrappers

- [x] 4.1 Create `ci/common/gates/tests/test_baseline_commit.py` over `ci/common/wrappers/baseline-commit.sh` with a stubbed `git` on the sandboxed `PATH`: the `CI_MERGE_REQUEST_DIFF_BASE_SHA` passthrough is verbatim, a resolvable trunk prints the merge-base, and an unresolvable trunk prints nothing with the documented note on stderr and exit 0 (the scan-everything direction). Prove the coverage by a deliberate mutation — make the wrapper print a wrong baseline or exit non-zero on the unresolvable case and watch the new test fail — then restore. Verify with `pnpm test:py`.
- [x] 4.2 Create `ci/common/gates/tests/test_python_tooling_helpers.py` over `py-tool.sh`, `lint-py.sh`, and `test-py.sh` with stubbed `python3`/`pip` materializing a fake venv: a stub tool exiting non-zero propagates the same exit through each wrapper (the verdict chain the gate-logic job rides), the missing-`TOOL` usage error exits 2, and the bootstrap installs from the pinned `requirements.txt`. Prove the coverage by a deliberate mutation — swallow the exit code in the wrapper and watch the new test fail — then restore. Verify with `pnpm test:py`.

## 5. Integration checks

- [x] 5.1 Run the full local gate surface on the completed change and report the real output: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and `pnpm test:py`.
- [x] 5.2 Confirm no stale references remain: a search shows no caller of the deleted `cached_release_asset`, the four new `*_SHA256` entries and `SEMGREP_RULES_SHA256` are present exactly once each in their committed sources, and both adapters' `lint` jobs run `pnpm typecheck` beside `pnpm lint`. Verify with a repository-wide search.

## Workflow follow-up

- Archive the change after the project's review requirements are satisfied (the archived spec delta updates `build-toolchain`).
- Observe the first real pipeline run on both providers after the merge: it is the first live byte-verification of the four committed asset digests and the rules-tarball pin, and the first run of the `typecheck` job.
