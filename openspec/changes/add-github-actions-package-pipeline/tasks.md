# Tasks

## 1. The package workflow and its wiring contract

- [ ] 1.1 Red: extend the GitHub wiring suite with the (package workflow, package template) descriptor and the one job-scoped write: job-for-job parity with `ci/templates/package.yml`, the single committed command, the pinned buildah image parity, `packages: write` valid on `docker-build` alone (a write permission on any other job is a deliberately bad sample that fails the suite, as are a bare-tag image reference and a digest artifact missing its always-publish step), no repository-secret context, and the per-ref concurrency declaration. Verify: `pnpm test:py` fails red — the suite demands a workflow that does not exist yet.
- [ ] 1.2 Green: add `.github/workflows/package.yml` (design D1–D5): the `docker-build` job on the pinned buildah image with `STORAGE_DRIVER: vfs` and `BUILDAH_ISOLATION: chroot`, the env mapping to ghcr.io with the per-job workflow token and the literal lowercase image path, `permissions: contents: read, packages: write` at job level only, the unchanged `ci/run-docker-build.sh` call, the digest artifacts uploaded with `if: always()`, and the per-ref concurrency group. Verify: `pnpm test:py` passes and `mise exec -- check-jsonschema --builtin-schema vendor.github-workflows .github/workflows/package.yml` exits 0.

## 2. The retired diagnostic

- [ ] 2.1 Remove the temporary database-listing diagnostic step from the build workflow's `grype-db` job — its own comment retires it now that the real runs proved the handoff (design D7). Verify: `pnpm test:py` still passes over `build.yml` and the step is gone.

## 3. Verification and documentation

- [ ] 3.1 Local proof through the emulation: run `pnpm ci:local:gh docker-build` against the local registry (the `add-local-pipeline-emulation` change's entry) — the committed wrapper pushes `:staging` locally and records the digest. Verify: the command completes with `reports/image-digest.txt` and `reports/image.env` produced, and no adapter or gate file changed.
- [ ] 3.2 The real run and the frozen facts: push the branch, observe the `package` workflow's run, and freeze the measured hosting form (design D4: the `container:` form stands, or the documented fallback is rewritten in its measured shape) and the token behavior verbatim in the workflow's comments — including a fork pull request failing the push closed. Update `README.md`: the package workflow joins the GitHub adapter section (parity, the ghcr target and its per-job credential, the fork-PR behavior), the deferral sentence shrinks to the `secure` stage, and the digest-refresh and action-SHA procedures now name `package.yml`. Verify: the real run's `docker-build` job passes with the digest artifact published, and the README names the commands exactly as run.
- [ ] 3.3 Whole-surface green after the change: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, and `pnpm test:py` exit 0. Verify: the named commands exit 0.
