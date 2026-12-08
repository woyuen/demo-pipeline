# Design

## Context

See proposal.md (Why) for the motivation: the adapter layer is the only
unverified layer locally. Today the local gate entry
(`ci/gates/local.py`, driven by the lefthook hooks) chains gate logic without
job boundaries, the hermetic wiring suites assert adapter structure
statically, and platform facts come from real runs. Local and CI already
share tool identity: the hook scanners are mise-pinned binaries at the same
versions as the CI images, and every CI image digest lives once in
`ci/tool-images.env`. The emulation sits strictly on top of that: it runs
the repository's own adapter files with the repository's own pinned images,
adding no second source of anything.

## Goals / Non-Goals

**Goals:**

- One committed, pinned, manual way per provider to run the pipeline's own
  adapter locally, with job selection, before pushing.
- The image build running for real locally against a throwaway registry, the
  committed build wrapper unchanged byte for byte.
- Guards that fail closed naming what is missing, hermetically tested.
- An explicit, documented fidelity boundary: structure and gates locally;
  platform facts on real runs.

**Non-Goals:**

- No proof of platform behavior: the emulators' tokens are synthetic (no
  OIDC, no real `GITHUB_TOKEN`, no ghcr.io push — the local registry covers
  the push), their artifact/cache mechanics are their own, and the runner's
  measured accommodations (uid, file-command permissions) do not exist in
  them. The OIDC trust flow is untouched by this change.
- No hook integration (the hooks stay fast; the committed local gate entry
  keeps the pre-commit/pre-push gates), no change to any adapter YAML, gate
  module, execution wrapper, installer, or existing pnpm script.
- No new security tool: the emulators schedule the existing gates; they
  produce the same reports the real jobs produce, locally.

## Decisions

**D1 — Emulator choice: `gitlab-ci-local` (GitLab), `act` (GitHub).**
Both are the established, purpose-built local emulators for their provider's
YAML, and both execute the repository's own adapter files. Rejected:
a hand-written graph interpreter (re-implements the providers' parsers — the
thing this project must not build); docker-compose replicas of the jobs
(a second, drifting pipeline definition); `gitlab-runner exec` (needs a real
runner, deprecated upstream); observing real runs only (the status quo —
the slow loop this change exists to shorten).

**D2 — Pinning: both emulators through mise, aqua backend.**
`aqua:nektos/act` and `aqua:firecow/gitlab-ci-local` in `mise.toml` — the
aqua backend verifies release checksums (the same property `vexctl` is
pinned for; the pipx version-only exception is avoided). The exact versions
are resolved and pinned by the change's first task and recorded in
`mise.toml`; a bump is an explicit reviewable change, refreshed like every
other pin. Fallback if `gitlab-ci-local` is absent from the aqua registry:
an exact-pinned pnpm devDependency (lockfile integrity), decided by that
first task — either way there is exactly one pinned source, consumed through
the same wrapper.

**D3 — Emulation images: pinned in `ci/tool-images.env`.**
Two new entries: `LOCAL_REGISTRY_IMAGE` (the throwaway registry) and
`ACT_RUNNER_IMAGE` (act's platform mapping for `ubuntu-24.04`, passed to act
as its `-P` runner image — act's built-in mapping floats by tag and is never
acceptable). The wrappers read both from the file; no digest literal appears
in any script or package script, and the digest guard's format check covers
the new entries with no change of its own. Digest refresh follows the
existing single procedure (resolve the new digest, one reviewable change).

**D4 — The local registry: loopback, dummy credentials, wrapper unchanged.**
The wrapper starts the pinned registry image on `127.0.0.1:5000` (fail-closed
naming the port if it is occupied), exports
`CI_REGISTRY=127.0.0.1:5000`, `CI_REGISTRY_IMAGE=127.0.0.1:5000/<project>`,
and dummy `CI_REGISTRY_USER`/`CI_REGISTRY_PASSWORD` values into the emulated
job environment, runs the emulator, and stops the container on exit. The
committed build wrapper (`ci/run-docker-build.sh`) is untouched: it logs in
(stdin password, as always), pushes, and records the digest the local
registry retained. If buildah refuses the plain-HTTP loopback registry, the
wrapper exports the documented `REGISTRIES_CONF` variable pointing at a
generated one-line insecure-registries conf — measured during implementation
before adding it (loopback registries may be insecure-by-default upstream).

**D5 — Invocation: two pnpm scripts, two thin wrappers, job selection.**
`pnpm ci:local [jobs…]` calls `ci/local-gitlab.sh`;
`pnpm ci:local:gh [jobs…]` calls `ci/local-github.sh`. POSIX sh, the same
thin-wrapper family as `run-*.sh`: guard (docker reachable, pinned entries
present, emulator resolvable through mise), read the pinned images, compose
the invocation, pass job names through (none means every job), start/stop the
local registry, propagate the emulator's exit code. No flag, threshold, or
verdict of their own. For act, the wrapper also exposes the host docker
socket into the emulated runner (the fallback jobs run `docker run` on the
runner; the exact act option is a measured fact of the first run) —
`gitlab-ci-local` needs no equivalent because the GitLab jobs run directly
in their images. Unsupported-key warnings from either emulator
(e.g. `workflow: auto_cancel`) are observed on the first run and documented
verbatim, not silenced.

**D6 — Tests: hermetic guard tests, at the wrapper-guard level.**
One pytest module under `test/gates/` (the `test_docker_build.py` pattern):
stub `docker` and stub emulator binaries on `PATH`, no network, no
container. It asserts the fail-closed guards (missing runtime, missing
pinned entries — each naming what is missing, no emulator started), the job
selection passthrough, the registry lifecycle (start, exported variables,
stop), the dummy credentials, and — as a static parse, the wiring-suite
style — that no digest literal appears in the wrappers and the pinned
entries they read exist in the file. This is the project's established level
for shell-wrapper guards: behavior-verifying, offline, deterministic. The
emulation runs themselves are developer commands and never tests.

## Risks / Trade-offs

- [act fidelity is the weaker of the two] → the spec's claim is structure,
  not platform; the README documents act's divergences (synthetic token, its
  own artifact/cache servers, a different runner image) so nobody treats a
  green local run as provider proof.
- [First local run is heavy (image pulls)] → the pinned images are the CI
  images the project already pulls in CI; the cost is once per machine, and
  job selection keeps iteration narrow.
- [Emulator drift from provider behavior] → both pins are explicit,
  reviewable versions; the fidelity boundary is a spec-level requirement,
  not a README courtesy.
- [The loopback registry could collide with a developer's own :5000] → the
  guard fails closed naming the port instead of silently reusing it.

## Migration Plan

Additive only: two scripts, two wrappers, pins, tests, README section.
Rollback is deleting them; nothing existing consumes the new files.

## Open Questions

Deferrable to implementation, none of them changes the specs or the task
breakdown: whether the aqua registry carries `firecow/gitlab-ci-local`
(otherwise the D2 fallback applies); whether buildah needs the D4
`REGISTRIES_CONF` accommodation for the loopback registry; the exact act
option for exposing the host docker socket; which unsupported keys
`gitlab-ci-local` warns about on `workflow: auto_cancel`.

## Measured answers (implementation, 2026-12-08)

- The aqua registry carries `firecow/gitlab-ci-local` (4.77.1) and
  `nektos/act` (0.2.99): the D2 fallback (an exact-pinned devDependency)
  does not apply.
- The D4 `REGISTRIES_CONF` question: needed, but not as a variable. The
  pinned buildah image does not honor the
  `CONTAINERS_REGISTRIES_CONF`/`REGISTRIES_CONF` environment overrides
  (measured: the containers stack loads only
  `/etc/containers/registries.conf` and its `.d` fragments), so the wrapper
  mounts a generated insecure-registries conf there, read-only, into every
  emulated job — in the v2 format, because the pinned skopeo's newer
  containers stack rejects v1 (measured: "registries.conf must be in v2
  format but is in v1"). The wrapper also needs two runner accommodations
  measured on the first run: `--privileged` (buildah's
  `unshare(CLONE_NEWUSER)` is otherwise refused) and `--network host` (the
  job container's own loopback is not the host's, so the loopback registry
  is otherwise unreachable). All recorded in the wrapper and the README.
- The emulator needs `rsync` on the host for its tracked-file sync; pinned
  as a checksum-verified static binary through mise's http backend (no
  aqua/registry backend carries rsync).
- `gitlab-ci-local` 4.77.1 emits no unsupported-key warning for
  `workflow: auto_cancel` (measured silent). It does warn, verbatim,
  about overriding the predefined variables `CI_REGISTRY,CI_REGISTRY_IMAGE`
  — expected: the local entry provides what the pipeline provides per job.

## Measured answers for the GitHub entry (2026-12-08)

- The `-P` mapping for `ubuntu-24.04` suppresses act's first-run
  default-image prompt; no act configuration file is needed or created.
- act auto-detects and bind-mounts the docker daemon socket into every
  emulated job by default; the wrapper passes no socket flag and never
  disables it.
- act's JavaScript actions (`upload-artifact`, `cache`, `download-artifact`)
  exec node inside the job container and the workflow images lack it; the
  CLI `--container-options` are ignored for jobs that declare `container:`
  (this adapter's jobs all declare their pinned images), so the wrapper
  seeds act's persistent `act-toolcache` volume (`/opt/hostedtoolcache`,
  empty until an act run creates it, not on the emulated PATH — measured)
  with the glibc node from the pinned `NODE_IMAGE`, the musl node from the
  pinned `ACT_NODE_IMAGE` (both with their linked `libatomic`/`libstdc++`/
  `libgcc`, which the job images lack), and a libc-detecting launcher, and
  extends the emulated PATH with `--env`. That required the third
  emulation pin, `ACT_NODE_IMAGE` (design D3's list grows by one; the
  spec's single-source requirement covers it unchanged).
- act's `--job` flag takes exactly one name (repeating it finds no
  stages); job selection runs sequential act invocations, stopping at the
  first failure. Ambiguous names across the two workflows pick act's first
  match silently (measured with `-j grype-db`).
- **Blocking measured limitation**: the workflows' JavaScript steps fail
  with `Input does not meet YAML 1.2 "Core Schema" specification:
  include-hidden-files` — an `@actions/core` `getBooleanInput` embedded
  inside the act binary rejects the boolean inputs (the real runner
  materializes them from the actions' `action.yml` defaults). The action
  process in the container is not the source (instrumenting its entry file
  showed its first line never executes while the error is emitted), and
  no act option bypasses the validation (`--env` is deleted for `uses:`
  steps; `--container-options` is ignored for jobs declaring `container:`;
  `--input`/`--input-file` are ineffective; there is no
  `--skip-input-validation`). Docker itself delivers hyphenated env names
  (verified at the daemon API), so the gap is act's delivery, not the
  container runtime. The GitHub entry therefore proves structure only —
  guards, job selection, exit propagation (hermetically tested) and
  `act --list`-style inspection — until act fixes it; the wrapper is
  ready as-is.
