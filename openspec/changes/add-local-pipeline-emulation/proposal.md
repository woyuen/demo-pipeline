# Proposal

## Why

The pipeline's adapter layer — the needs graph, the contract transport, the
artifact and dotenv handoffs between jobs — is the only layer with no local
verification. Gate logic runs locally through the committed local gate entry,
and adapter structure is asserted statically by the hermetic wiring suites,
but everything about how jobs are wired together is proven only on real
provider runs: every platform fact in the two GitHub workflows (the
Kingfisher file-command EACCES, the cache reservation races, the missing base
commit in the shallow checkout) was discovered by pushing first. Emulating
both providers locally with the established tools — `gitlab-ci-local` for the
GitLab adapter, `act` for the GitHub adapter — shortens that loop: the wiring
itself becomes exercisable before the push.

## What Changes

- Two pinned local emulators join the local tooling: `gitlab-ci-local` runs
  `.gitlab-ci.yml` with its `ci/templates/` includes, `act` runs the
  `.github/workflows/*.yml` files. Both are pinned through mise like the rest
  of the local tooling (the aqua backend, checksum-verified), and neither is a
  security tool: no scanner, no gate, no new security artifact — the emulators
  produce the same reports the real jobs produce, locally.
- Two manual pnpm scripts — `ci:local` (GitLab) and `ci:local:gh` (GitHub) —
  with optional job-name arguments (default: every job), each a thin call into
  a committed policy-free wrapper under `ci/` that guards its prerequisites
  fail-closed (docker reachable, pinned versions resolved, emulation images
  present in the pinned file) and composes the emulator invocation. The
  wrappers carry no gate policy of their own.
- A throwaway local registry (a pinned `registry` image on a loopback address,
  started and stopped by the wrapper) lets the `docker-build` job run for real
  locally: the dummy registry credentials exist only in the emulated job
  environment, `ci/run-docker-build.sh` runs unchanged byte for byte, and no
  real registry is ever contacted.
- The emulators' own runtime images — the `act` runner-image mapping and the
  local registry image — are pinned as tag plus sha256 digest in
  `ci/tool-images.env`, the single source; no digest literal appears in any
  script or package script.
- Hermetic pytest coverage of the wrappers' guards (stubbed docker, stubbed
  emulator on `PATH`, no network, no container), following the existing
  image-build wrapper's test pattern. The emulator runs themselves are
  developer commands, never part of the hermetic suites.
- `README.md`: the local-verification story (gate logic, adapter structure,
  platform facts — and which layer each tool proves), the documented fidelity
  boundary per emulator, and the refresh procedure for the new pins.

## Capabilities

### New Capabilities

None. Local emulation is a new behavior of the capability that already owns
the adapters and the local toolchain, exactly as the two GitHub-adapter
changes extended it.

### Modified Capabilities

- `build-toolchain`: add the local-emulation requirements — the adapters run
  locally through pinned emulators invoked by committed pnpm scripts; a local
  run claims the needs graph, the contract transport, the unchanged wrappers,
  and fail-closed behavior, and never claims the platform's measured
  accommodations (those stay on real runs); the local image build targets an
  ephemeral local registry with dummy credentials; the local entries guard
  their prerequisites fail-closed, their guards are hermetically tested, and
  the hooks do not run them.

## Impact

- New files: `ci/local-gitlab.sh`, `ci/local-github.sh` (thin, policy-free
  execution wrappers — the same category as the `run-*.sh` family), and their
  hermetic guard tests under `test/gates/`.
- Modified: `mise.toml` (the two emulator pins), `ci/tool-images.env` (the
  local registry and the act runner image), `package.json` (the two pnpm
  scripts), `README.md`.
- Reused unchanged, byte for byte: `.gitlab-ci.yml`, `ci/templates/*.yml`,
  `.github/workflows/*.yml`, every `ci/gates/` module, every `run-*.sh`
  wrapper (including `ci/run-docker-build.sh`), every installer, the pnpm
  command surface as it exists, the lefthook hooks, and
  `ci/gates/local.py`.
- Out of scope (explicitly not covered): any change to an adapter YAML file,
  gate module, execution wrapper, installer, or existing pnpm script; any
  claim that a green local run proves the platform's behavior — the runner
  uid accommodations, the file-command permissions, the cache semantics, and
  the token permissions are real-run facts and stay there; any hook
  integration (the hooks stay fast; the committed local gate entry keeps the
  pre-commit and pre-push gates); the `package` and `secure` stages on GitHub
  (later changes); wiring a real registry or any real credential into a
  local run; no product code, no API route (nothing BREAKING), no Dockerfile
  or migration change; no new security tool.
