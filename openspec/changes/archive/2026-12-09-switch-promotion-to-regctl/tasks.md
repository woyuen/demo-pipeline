# Tasks

## 1. The promotion tool pin (red)

- [x] 1.1 Red: extend the hermetic suites for the new pin — the tooling test demands `REGCTL_VERSION` and `REGCTL_SHA256` in `ci/tool-versions.list` and `SKOPEO_IMAGE`'s absence from `ci/tool-images.env`; the promotion suite's stub rename (the wrapper still calls skopeo, so the stub-demanding tests fail red). Verify: `pnpm test:py` fails red naming the missing version entries and the unchanged wrapper.

## 2. The installer and the wrapper (green)

- [x] 2.1 Green: `ci/install-regctl.sh` — the committed-digest installer (the twin of `ci/install-cyclonedx-cli.sh`): `REGCTL_VERSION`/`REGCTL_SHA256` consumed from `ci/tool-versions.list`, the tarball-cache-aware download, the committed-digest verification before installation, fail-closed naming the tool; the binary lands on PATH as `regctl` with no apk packages (static binary, verified on the pinned Alpine base). Verify: the installer's hermetic tests pass, including the tampered-asset and missing-version deliberate bad samples observed failing.

- [x] 2.2 Green: rewrite `ci/run-docker-promote.sh`'s registry calls from skopeo to regctl 0.12.0 — `regctl auth login` (password on standard input into the job-local config, never an argument), `regctl image copy` (the single registry-to-registry transfer, source addressed by digest), `regctl manifest get` (the fresh-output check reading the digest the registry retains for the promoted tag) — with every guard, the in-job evidence audit, and the digest-equality fail-closed checks unchanged. Verify: `pnpm test:py` passes with the regctl stub, including the deliberate bad samples (missing evidence report, digest mismatch, failed authentication) each observed failing the wrapper.

## 3. The adapters' hosting (green, both providers)

- [x] 3.1 Green: move both promotion jobs to the pinned Alpine base runtime fallback — `ci/templates/secure.yml` and `.github/workflows/secure.yml` drop the `SKOPEO_IMAGE` container form for the grype-db shape (installer and wrapper chained in one invocation, workspace read-only, only `reports/` and the tarball cache mounted read-write); `SKOPEO_IMAGE` leaves `.gitlab-ci.yml` and `ci/tool-images.env`. Verify: the two adapter wiring suites pass — `test_adapter_wiring.py` (the promotion-hosting test rewritten for the fallback shape) and `test_github_adapter_wiring.py` (the promotion's hosting data moved from `container_images` to `fallbacks`) — with their non-conforming mutations observed failing.

## 4. Measurement and documentation

- [x] 4.1 The local registry trial re-measured with regctl (design D4): the README's format-trial flow re-run — buildah staging push into the local registry, regctl promotion by digest, the retained-digest read — freezing the digest-preservation fact and the failed-authentication fail-closed behavior; update `README.md`: the promotion's tool and trial commands now name regctl exactly as run, the skopeo GC incidents recorded as resolved by this change, the digest-refresh procedure re-scoped to the remaining image pins plus the regctl version/digest bump procedure. Verify: the trial's commands exit 0 and the README names them exactly as run.

- [x] 4.2 Whole-surface green after the change: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and `pnpm test:py` exit 0. Verify: the named commands exit 0.

## Workflow follow-up

- Archive the change after the project's review requirements are satisfied; before archive confirm the deliberate samples were observed failing (the installer's and the wrapper's bad samples, the wiring suites' mutations) and the trial's promotion observed passing on the local registry (4.1), per the archive guidance.
- The first real run on each provider after landing freezes the platform facts (the regctl promotion on the real registry, both adapters' promotion jobs green) — same discipline as every port's facts.
