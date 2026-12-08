# Tasks

## 1. Pins and the single source

- [ ] 1.1 Pin the two emulators through mise (design D2): resolve the current stable releases and add `aqua:nektos/act` and `aqua:firecow/gitlab-ci-local` to `mise.toml`; if the aqua registry lacks gitlab-ci-local, apply the documented fallback (an exact-pinned devDependency through the committed lockfile). Verify: `mise exec -- act --version` and `mise exec -- gitlab-ci-local --version` print the pinned versions and exit 0.
- [ ] 1.2 Add the emulation image entries to `ci/tool-images.env` (design D3): resolve the digests and add `LOCAL_REGISTRY_IMAGE` and `ACT_RUNNER_IMAGE` as tag plus sha256. Verify: `PYTHONPATH=ci python3 -m gates.check_digests` exits 0 over the extended file, with the guard unchanged.

## 2. The GitLab local entry

- [ ] 2.1 Red: the hermetic guard tests for the GitLab local entry (design D6), docker and gitlab-ci-local stubbed on `PATH`: a missing container runtime fails closed naming it and a missing `LOCAL_REGISTRY_IMAGE` entry fails closed naming it (the deliberately bad samples); job names pass through to the emulator (none means every job); the wrapper starts the pinned registry on the loopback address, exports the local registry variables with dummy credentials, and stops the container on exit; no hook command invokes an emulator. Verify: `pnpm test:py` fails on the new module.
- [ ] 2.2 Green: implement `ci/local-gitlab.sh` and the `ci:local` pnpm script (design D5) — fail-closed guards, pinned-file reads, the registry lifecycle, exit-code propagation, no gate policy of their own. Verify: `pnpm test:py` passes.
- [ ] 2.3 Measured local proof and its documentation: run `pnpm ci:local docker-build` against the local registry (the committed build wrapper unchanged), then a wider run (`pnpm ci:local`); record the measured accommodations verbatim (the design D4 REGISTRIES_CONF question, unsupported-key warnings) and document the GitLab entry in `README.md`. Verify: both commands run to completion locally and the README section names them exactly as run.

## 3. The GitHub local entry

- [ ] 3.1 Red: the hermetic guard tests for the GitHub local entry, docker and act stubbed on `PATH`: the same fail-closed guards (a missing runtime, a missing `ACT_RUNNER_IMAGE` entry — the bad samples), the runner image read from the pinned file, the host-docker-socket option, and job-name passthrough. Verify: `pnpm test:py` fails on the new module.
- [ ] 3.2 Green: implement `ci/local-github.sh` and the `ci:local:gh` pnpm script (design D5). Verify: `pnpm test:py` passes.
- [ ] 3.3 Measured local proof and its documentation: run `pnpm ci:local:gh sast` (the socket-exposed fallback job) and `pnpm ci:local:gh` over both workflows; record act's measured divergences verbatim (the synthetic token, its own artifact and cache handling) and document the GitHub entry beside the GitLab one, with the fidelity boundary for both. Verify: both commands run locally and the README states what a local run proves and what only a real run proves.

## 4. Integration verification

- [ ] 4.1 Whole-surface green after the change: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, and `pnpm test:py` exit 0, and the full local GitLab run (`pnpm ci:local`, image build through promotion against the local registry) completes. Verify: the named commands exit 0.
