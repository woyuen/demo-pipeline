# Tasks

## 1. The image build caches its layers (design D1) — superseded

Superseded by the revised user decision (2026-12-02, second measure): the
build-layer cache is removed (section 6). Tasks 1.1–1.2 were completed and
their artifacts (the persisted storage, the `--layers` flag, the cache
declaration) were then withdrawn with the cache; tasks 1.3–1.4 never ran.
The measured facts that motivated the experiment stay recorded in design
D1 and the `ci/run-docker-build.sh` header, so a future change can re-open
the question with the same instruments.

## 2. The promotion copies by digest with skopeo (design D2)

- [x] 2.1 Pin the tool image: resolve the current `quay.io/skopeo/stable`
  tag and its sha256 digest, add `SKOPEO_IMAGE` to `ci/tool-images.env`,
  declare it once in the root `variables:` block, and extend the digest
  guard expectations so the entry is required (test first in
  `test/gates/test_check_digests.py`). Measure on the pinned image that
  `skopeo copy` preserves the manifest digest between two registry
  references and that a bad-credential or unreachable-registry copy exits
  non-zero. Record the measured facts in the `ci/run-docker-promote.sh`
  header comment. Verify: `PYTHONPATH=ci python3 -m gates.check_digests`
  exits 0 (through `pnpm test:py`) and the guard fails when the entry is
  removed (bad sample).
- [x] 2.2 Rewrite `test/gates/test_docker_promote.py` first (red): the
  wrapper runs `skopeo copy` from the staged **digest** to the commit tag,
  re-reads the retained digest of the promoted tag (bad sample: a registry
  retaining a different digest for the tag fails closed naming both), the
  credentials reach skopeo through the environment only, a failed copy
  publishes no pushed-digest artifact, and the copy is never addressed by
  the `staging` tag. Then rewrite `ci/run-docker-promote.sh` to pass it.
  Verify: `pnpm test:py` covers the copy, the mismatch and the fail-closed
  paths; the trial registry flow (README commands) still verifies the
  digest equality end to end.
- [x] 2.3 Move the `docker-promote` job to `$SKOPEO_IMAGE` (entrypoint
  cleared if needed so the job shell runs) and update the README trial
  section to the skopeo flow. Verify: the pre-commit schema check and the
  Semgrep image rule pass on the staged files, and a GitLab trial promotes
  the tag with the digest-equality audit passing.

## 3. Installer tarballs from the project cache (design D3)

- [x] 3.1 Extend `ci/lib.sh` with the cached-tarball helper and rewrite
  `test/gates/test_residual_shell.py` first (red): the helper fetches the
  checksums file fresh on every run, takes the tarball from the cache when
  present (a stubbed wget counts fetches: the tarball URL is fetched only
  on a cache miss), verifies the tarball against the fresh checksums
  before extraction, and on a mismatch fails closed naming the tool and
  installing nothing (the bad sample: a tampered cached tarball). Then
  implement the helper and switch `ci/install-*.sh` to it. Verify:
  `pnpm test:py` green with the miss, the hit, and the tampered-tarball
  cases named.
- [x] 3.2 Declare the tarball cache on the jobs that run the installers
  (the supply-chain executions and `grype-db`): a cache entry keyed by the
  tool version (`SYFT_VERSION`/`GRYPE_VERSION`/`COSIGN_VERSION` — a version
  bump changes the key). Verify: the adapter schema check passes and a
  GitLab trial shows the second pipeline's installs fetching the checksums
  file but not the tarball.

## 4. Documentation and integration (design D4)

- [x] 4.1 Update the README: the runner `pull_policy` section (E, verified
  current with the skopeo image), the promotion flow's description (copy by
  digest), the build-cache description with its branch-isolation
  condition, and the refresh procedure (a buildah bump still re-runs the
  build; a skopeo digest bump re-runs the promotion). Verify: the
  documented trial commands run as written where offline-runnable.
- [x] 4.2 Record the measured wall-clocks in the README wall-clock section:
  the cold first run of this change (caches empty, cache-fill cost
  included) measured **8 min 53 s** on 2026-12-02 — record it beside the
  6 min 05 s single-scanner baseline — then measure and record the warm
  run (restored caches) with the per-job evidence (the build job reusing
  the layer, the promotion job's single copy). Verify: the README states
  the cold and warm durations and the expected mechanisms are visible in
  the job logs.
- [x] 4.3 Full local suite on the finished change: `pnpm lint`,
  `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm lint:py`, `pnpm
  test:py` all green, reporting the actual output of each. Verify: every
  command exits 0 with the real output reported.
- [x] 4.4 Declare the redundant-pipeline auto-cancel explicitly —
  `workflow:auto_cancel:on_new_commit: interruptible`, every job
  inheriting `default: interruptible: true` (user decision 2026-12-02,
  second measure) — lock it in `test_adapter_wiring`, and document it in
  the README with the project-setting condition ("Auto-cancel redundant
  pipelines"). Verify: the schema check passes and the adapter test is
  green.

## 5. The trivial prepare-run pairs merge (design D5, revised user decision 2026-12-02)

- [x] 5.1 Rewrite `test/gates/test_docker_build.py` first (red): the build
  wrapper validates its own inputs fail-closed — each registry variable it
  consumes named when unset or empty, the Dockerfile present, the staging
  reference composed there — with no preparation job and no contract
  dotenv. Then rework `ci/run-docker-build.sh` to pass it and remove
  `ci/gates/docker_build.py` from the pipeline: the adapter's
  `docker-build-prepare` job goes away and `docker-build` declares
  `needs: []`. Verify: `pnpm test:py` green with every fail-closed case
  named, and `test_adapter_wiring` no longer expects the prepare job.
- [x] 5.2 Rewrite `test/gates/test_supply_sbom.py` first (red): the
  catalogue wrapper validates the digest contract fail-closed —
  `IMAGE_DIGEST` a sha256 identity, the registry variables present — with
  no preparation job. Then rework `ci/run-sbom.sh` and remove the
  `gates.supply_chain sbom` entry from the pipeline: the
  `supply-chain-sbom-prepare` job goes away and `supply-chain-sbom` needs
  `docker-build` only, receiving `IMAGE_DIGEST` through the dotenv report.
  Verify: `pnpm test:py` green naming each fail-closed case; the VEX
  preparation's catalogue validation is unchanged.
- [x] 5.3 Rewrite `test/gates/test_docker_promote.py` first (red): the
  promotion wrapper audits the evidence set in-job before the copy — every
  expected report present and non-empty, the recorded digest equal to the
  scanned one, both sha256 identities — keeping every existing guarantee.
  Then rework `ci/run-docker-promote.sh` and the adapter:
  `docker-promote-prepare` goes away and `docker-promote` needs the eight
  evidence jobs directly. Verify: `pnpm test:py` covers the
  audit-before-copy ordering and every fail-closed path, and
  `test_adapter_wiring` asserts the new needs graph.
- [x] 5.4 Update AGENTS.md: the gate-logic rule gains the documented
  exception — the merged trivial pairs validate in POSIX-sh wrappers,
  fail-closed and hermetically tested, while every non-trivial preparation
  stays Python on `PYTHON_IMAGE` — and the local hooks/README wording is
  reconciled with it.
- [x] 5.5 Full local suite again after the merge: `pnpm lint`,
  `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm lint:py`, `pnpm
  test:py` all green; then a GitLab trial shows the three merged jobs
  guarding and running as before (a missing variable fails a job closed;
  the promotion audit fails before any copy on the bad sample) with three
  fewer jobs on the critical path.

## 6. The build cache is removed (revised user decision, second measure)

- [x] 6.1 Remove the build cache: rewrite `test/gates/test_docker_build.py`
  first (red — drop the persisted-storage expectations: no conf path, no
  `--layers`, no fall-back case), then `ci/run-docker-build.sh` (plain cold
  `buildah build`, no storage conf), the adapter (`docker-build` loses its
  cache block) and `.gitignore` (no `.buildah/`). Verify: `pnpm test:py`
  green with every fail-closed guard still named, and the schema check
  passes.
- [x] 6.2 Update the README: the layer-cache section becomes the
  build-storage note (the cold build by measurement; the fuse-overlayfs
  option documented as a runner-operator decision — it requires a
  privileged runner, measured refused in the unprivileged job), and the
  refresh procedure drops the buildah-cache wording.
- [x] 6.3 GitLab trial: the `docker-build` job runs cold with no cache
  step (no "Restoring cache" in the job log), the staged digest still
  equals the registry's retained digest, and the warm wall-clock is
  measured for task 4.2.

## Workflow follow-up

- Archive the change only after tasks 4.2, 5.5 and 6.3: the measured
  wall-clocks (cold 8 min 53 s and the warm run) are then recorded against
  the 6 min 05 s baseline of the single-scanner pipeline, and the merged
  jobs and the cache-less build are proven on GitLab.
