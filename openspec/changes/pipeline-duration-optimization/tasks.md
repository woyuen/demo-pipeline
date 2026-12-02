# Tasks

## 1. The image build caches its layers (design D1)

- [ ] 1.1 Measure the pinned buildah's layer-reuse behavior with a persisted
  storage root: a second `buildah build` with unchanged `Dockerfile` and
  lockfiles reuses the dependency-install layer instead of re-running it
  (`RUN` steps not re-executed), a changed input re-executes the changed
  step, and a login performed with a storage-conf-scoped graphroot writes
  no credential into the persisted root. Record the measured facts in the
  `ci/run-docker-build.sh` header comment. If layer reuse does not occur
  with a persisted storage on the pinned buildah, stop and report before
  implementing the cache. Verify: the wrapper header documents each
  measured fact.
- [ ] 1.2 Rewrite `test/gates/test_docker_build.py` first (red): the
  contract carries the storage-conf path (a project-directory storage root
  the job can cache) and keeps every existing guarantee (staging ref,
  digest-only handoff, no final reference, credentials on standard input);
  a corrupt or incompatible storage root in the cache makes the wrapper
  fall back to a cold build without failing (the bad sample: a truncated
  storage archive). Then update `ci/run-docker-build.sh` to pass it.
  Verify: `pnpm test:py` green with the fail-open-to-cold case named.
- [ ] 1.3 Rewire the `docker-build` job: declare the storage root as a
  project cache with the ref-slug-prefixed, files-hashed key
  (`Dockerfile`, `pnpm-lock.yaml`) from design D1, pull-push policy on the
  protected branch's namespace by construction of the key. Verify: the
  pre-commit schema check passes on the staged files, the
  `test_adapter_wiring` expectations still pass, and a trial build on
  GitLab shows the second pipeline's build reusing the layer (the job log
  shows the cached `RUN` step) with the recorded digest equal to the
  registry's retained digest.
- [ ] 1.4 Trial the security condition: a merge-request pipeline's build
  writes only its own ref-scoped cache key, and a subsequent pipeline of
  the protected branch does not read it (the cache-restore step names a
  different key). Verify: the observed cache keys in the two pipeline logs
  differ and the protected pipeline's restore misses the MR-written entry.

## 2. The promotion copies by digest with skopeo (design D2)

- [ ] 2.1 Pin the tool image: resolve the current `quay.io/skopeo/stable`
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
- [ ] 2.2 Rewrite `test/gates/test_docker_promote.py` first (red): the
  wrapper runs `skopeo copy` from the staged **digest** to the commit tag,
  re-reads the retained digest of the promoted tag (bad sample: a registry
  retaining a different digest for the tag fails closed naming both), the
  credentials reach skopeo through the environment only, a failed copy
  publishes no pushed-digest artifact, and the copy is never addressed by
  the `staging` tag. Then rewrite `ci/run-docker-promote.sh` to pass it.
  Verify: `pnpm test:py` covers the copy, the mismatch and the fail-closed
  paths; the trial registry flow (README commands) still verifies the
  digest equality end to end.
- [ ] 2.3 Move the `docker-promote` job to `$SKOPEO_IMAGE` (entrypoint
  cleared if needed so the job shell runs) and update the README trial
  section to the skopeo flow. Verify: the pre-commit schema check and the
  Semgrep image rule pass on the staged files, and a GitLab trial promotes
  the tag with the digest-equality audit passing.

## 3. Installer tarballs from the project cache (design D3)

- [ ] 3.1 Extend `ci/lib.sh` with the cached-tarball helper and rewrite
  `test/gates/test_residual_shell.py` first (red): the helper fetches the
  checksums file fresh on every run, takes the tarball from the cache when
  present (a stubbed wget counts fetches: the tarball URL is fetched only
  on a cache miss), verifies the tarball against the fresh checksums
  before extraction, and on a mismatch fails closed naming the tool and
  installing nothing (the bad sample: a tampered cached tarball). Then
  implement the helper and switch `ci/install-*.sh` to it. Verify:
  `pnpm test:py` green with the miss, the hit, and the tampered-tarball
  cases named.
- [ ] 3.2 Declare the tarball cache on the jobs that run the installers
  (the supply-chain executions and `grype-db`): a cache entry keyed by the
  tool version (`SYFT_VERSION`/`GRYPE_VERSION`/`COSIGN_VERSION` — a version
  bump changes the key). Verify: the adapter schema check passes and a
  GitLab trial shows the second pipeline's installs fetching the checksums
  file but not the tarball.

## 4. Documentation and integration (design D4)

- [ ] 4.1 Update the README: the runner `pull_policy` section (E, verified
  current with the skopeo image), the promotion flow's description (copy by
  digest), the build-cache description with its branch-isolation
  condition, and the refresh procedure (a buildah bump still re-runs the
  build; a skopeo digest bump re-runs the promotion). Verify: the
  documented trial commands run as written where offline-runnable.
- [ ] 4.2 Measure the wall-clock on the first GitLab run of this change and
  record it next to the 6 min 05 s baseline in the README wall-clock
  section, with the per-job evidence (the build job reusing the layer, the
  promotion job's single copy). Verify: the README states both durations
  and the expected mechanisms are visible in the job logs.
- [ ] 4.3 Full local suite on the finished change: `pnpm lint`,
  `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm lint:py`, `pnpm
  test:py` all green, reporting the actual output of each. Verify: every
  command exits 0 with the real output reported.

## Workflow follow-up

- Archive the change only after task 4.2: the measured wall-clock is then
  recorded against the 6 min 05 s baseline of the single-scanner pipeline.
