# Tasks

Every task is a red-green-refactor increment: the failing test is written and
run first (`pnpm test:py`), then the minimal implementation, then refactor
with the suite green. `pnpm lint:py` rides along with every wiring-suite
change, `pnpm lint` with every other file. No task bypasses hooks or weakens
a check; the GitLab adapter, the check workflow, and every `ci/` gate file
stay byte-identical throughout.

## 1. Wiring-suite core (refactor, suite green throughout)

- [x] 1.1 Parameterize `test/gates/test_github_adapter_wiring.py` over (workflow, GitLab template, job set) descriptors with the existing check descriptor only: every check keeps its meaning, still passes against the committed files, and still fails on its in-memory non-conforming mutation; no build descriptor exists yet. Verify: `pnpm test:py`, `pnpm lint:py`.

## 2. The build workflow, red-green through the suite

- [x] 2.1 Workflow frame: red — add the build descriptor asserting the frame (workflow-level permissions exactly `contents: read`, no job-level permissions, triggers `push` and `pull_request` only, no `pull_request_target`, no `secrets` context, a per-ref concurrency group with `cancel-in-progress: true`, `runs-on: ubuntu-24.04`, every checkout `persist-credentials: false`); the suite fails while `.github/workflows/build.yml` is absent, and every frame check also fails on an in-memory non-conforming sample. green — the workflow frame, reusing the four SHA-pinned actions the check workflow resolved. Verify: `pnpm test:py`.
- [x] 2.2 Jobs, needs, and images: red — extend the suite's parity checks for the build descriptor: job-for-job parity with `ci/templates/build.yml` (the seven names, the identical commands — `pnpm build`, `pnpm test`, the `ci/lint-py.sh` + `ci/test-py.sh` chain, the two `PYTHONPATH=ci python3 -m gates.…` preparations, `ci/run-sast.sh`, `ci/run-sca.sh`), the prefetch twin `grype-db` with `sca-prepare needs [grype-db]` and `sca needs [grype-db, sca-prepare]`, `sast-prepare` declaring `BASELINE_COMMIT: ${{ github.event.pull_request.base.sha }}`, the Node setup twin on `build` and `test` (the same install steps and lockfile-keyed store cache the check workflow's `lint` runs), every image reference — job containers and runtime invocations alike — matching `ci/tool-images.env` entry-for-entry, and no gate-policy token (`--fail-on`, `--severity`, `--exit-code`) inline; each check also fails on an in-memory non-conforming sample (a database consumer missing its prefetch need, a drifted image literal, an inlined flag). green — the jobs and their edges. Verify: `pnpm test:py`.
- [x] 2.3 Hosting, contracts, and evidence: red — extend the suite: `sast` and `sca` execute their pinned images through the container runtime with the entrypoint cleared, the workspace mounted read-only, the report and cache directories mounted read-write over it, and the measured accommodations in place (`chmod 0777` on the report directory, the runner uid with the writable bin mount, the pre-created writable directories), the contract variables passed into the container by name, the PyYAML tracking pin riding inside the `sast` invocation, the contract handoff pairs (`sast-contract`, `sca-contract` uploaded with `if-no-files-found: error`, downloaded by name, loaded by `ci/load-contract.sh` before each wrapper, never sourced), the evidence uploads `if: always()` (`reports/semgrep.sarif`, `reports/grype-sca.json` and `reports/grype-sca.sarif`), and the `grype-db` twin's body identical to the check workflow's job (same caches, same chained scripts, no verdict of its own); each check also fails on an in-memory non-conforming sample. green — the full job bodies. Verify: `pnpm test:py`, `pnpm lint`.

## 3. Shared guards' coverage of the new file

- [x] 3.1 Prove the standing guards already cover the new file: the repository-owned image-pinning rule reports no finding for the committed workflow while its existing GitHub-workflow bad samples (a bare-tag `container:` reference, a bare-tag runtime-invoked image) still fail naming the rule, and the pinned schema command accepts the file: `mise exec -- check-jsonschema --builtin-schema vendor.github-workflows .github/workflows/build.yml`. Extend a rule pattern only on a demonstrated gap, with its failing bad sample written first. Verify: `pnpm test:py` and the schema command's real output.

## 4. Documentation

- [x] 4.1 Document the build workflow in `README.md`: its job-for-job parity with the GitLab build template, the prefetch-twin deviation (GitHub declares no cross-workflow `needs`; the twin reuses the shared cache keys and the committed script's 18-hour window, so a fresh database makes it a restore-plus-early-exit) beside the concurrency deviation, the hosting forms (containers where the runner can host the pinned image, runtime fallback with the measured accommodations where it cannot), and the digest-refresh procedure now naming four places (`ci/tool-images.env`, the GitLab root block, `check.yml`, `build.yml`). Verify: every documented command runs as written.

## 5. Full verification

- [x] 5.1 Whole-suite check: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py` all green — report the real output of each.
- [ ] 5.2 Integration observation (CI-only wiring): the operator pushes the branch and one real GitHub run is observed — the eight jobs run, `sast-prepare`'s contract reaches `sast` and `sca-prepare`'s reaches `sca`, the `grype-db` twin restores the shared cache (no second database download), `sast` and `sca` execute through the runtime fallback in their pinned images, the evidence artifacts are downloadable, and a second push cancels the in-flight run. If the runner measures a hosting form differently than the design predicts, record the measured fact as an integration amendment, move the job to the measured form, and re-freeze it in the wiring tests.

## Workflow follow-up

- Archive the change after the review requirements are satisfied and task 5.2's run confirms the wiring on the real platform.
- The remaining GitHub stages (`package`, `secure`) are separate later changes; they follow the adapter patterns this change measures, and the OIDC/GHCR boundary stays fixed (the check change's design D11 and this change's D11).
- After archive, the `build-toolchain` main spec carries the two-workflow requirements; the parameterized wiring suite is the standing enforcement for every future workflow file.
