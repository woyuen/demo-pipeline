# Plan: local pipeline emulation + GitHub package stage

Status: captured, not implemented. The two OpenSpec changes below are
scaffolded with all four planning artifacts each (proposal, specs, design,
tasks) and pass `openspec validate`; implementation is pending, test-first
per `openspec/config.yaml` and `AGENTS.md`. Source: exploration session of
2026-12-08 (openspec-explore).

## Current state (verified)

- GitLab adapter complete: `.gitlab-ci.yml` + `ci/templates/{check,build,package,secure}.yml`
  (stages check, build, package, secure).
- GitHub adapter partial: `.github/workflows/check.yml` (MR #1) and
  `.github/workflows/build.yml` (MR #2, HEAD 9a23283). The `package` and
  `secure` stages remain GitLab-only (README, "CI pipeline (GitHub Actions)").
- `docker-build` (GitLab stage `package`) runs `ci/run-docker-build.sh`
  unchanged: buildah build + push `$CI_REGISTRY_IMAGE:staging` +
  `--digestfile` recorded into `reports/image-digest.txt` and
  `reports/image.env` (dotenv artifact). Fail-closed guards on
  CI_REGISTRY, CI_REGISTRY_IMAGE, CI_REGISTRY_USER, CI_REGISTRY_PASSWORD,
  and the Dockerfile's presence.
- Local verification today covers gate logic (`ci/gates/local.py`, used by
  lefthook hooks) and adapter structure statically
  (`test/gates/test_github_adapter_wiring.py`, `test_adapter_wiring.py`,
  hermetic under `pnpm test:py`). Nothing exercises the adapter layer
  (needs graph, contract transport, artifacts, dotenv injection, caches)
  locally; those facts were measured on real runs only.
- Local pins live in `mise.toml` (python 3.13, pipx:semgrep,
  pipx:kingfisher-bin, pipx:check-jsonschema, aqua:openvex/vexctl — the aqua
  backend verifies checksums; pipx is version-only, documented exception).
- `ci/tool-images.env` is the single source of image identity
  (tag@sha256 everywhere, bare tags never).
- Leftover: `.github/workflows/build.yml`, job `grype-db`, step "Show the
  database directory before the upload" — self-described temporary wiring
  diagnostic (task 4.1, "removed once the run proves the handoff"); the
  2026-12-08 real run (fix-grype-db-cache-handoff, archived) proved the
  handoff. Removal pending; fold it into change 2 (both touch the GitHub
  workflows).

## Confirmed decisions (user, 2026-12-08)

1. Emulator claim = structure + gates only: the needs graph, contract
   transport (dotenv loaded as data), unchanged wrappers, fail-closed
   behavior. Platform facts (runner uid, EACCES accommodations, cache
   races, docker socket behavior) stay proven on real runs. act does not
   reproduce the GitHub runner, the real GITHUB_TOKEN, or the measured
   accommodations; a green local run is never claimed as provider proof.
2. Local docker-build runs against an ephemeral local registry: pinned
   `registry:2` image on localhost:5000, started/stopped by the local
   wrapper, dummy CI_REGISTRY* credentials injected. `ci/run-docker-build.sh`
   stays byte-for-byte unchanged. No real credential exists locally.
3. GitHub staging push target = ghcr.io + per-job `GITHUB_TOKEN`
   (the twin of GitLab's ephemeral CI_REGISTRY_USER/CI_REGISTRY_PASSWORD):
   env mapping CI_REGISTRY=ghcr.io, CI_REGISTRY_IMAGE=ghcr.io/<owner>/<repo>
   (lowercase), CI_REGISTRY_USER=${{ github.actor }},
   CI_REGISTRY_PASSWORD=${{ secrets.GITHUB_TOKEN }}; `packages: write` at job
   level only. Consequence accepted: on fork PRs the token is read-only, the
   job fails closed (consistent with the fork-safety design).
4. Two OpenSpec changes, emulators first: change 1 adds the local emulation
   capability; change 2 ports the package stage using it plus one real
   GitHub run to freeze the platform facts.
5. Invocation = manual pnpm scripts only (e.g. `pnpm ci:local`,
   `pnpm ci:local:gh`, job selection as arguments). Hooks stay fast;
   `ci/gates/local.py` keeps the pre-commit/pre-push gates.

## Proposed defaults (unchallenged, revisit if the user objects)

- `act` pinned via mise aqua backend (`aqua:nektos/act`, checksum-verified
  like vexctl); `gitlab-ci-local` pinned as a pnpm devDependency (lockfile
  integrity), or aqua if it ships there — design detail.
- act's runner image pinned via `-P ubuntu-24.04=<tag>@sha256:<digest>`; the
  digest joins `ci/tool-images.env` (single source; bare/floating tags are
  never acceptable, including the emulator's own runtime).
- `package.yml` is a separate GitHub workflow (one GitLab stage = one
  GitHub workflow, as check.yml/build.yml).
- The known-fidelity notes are documented in README, not silently
  discovered later: gitlab-ci-local is expected to be the more faithful
  emulator (jobs run directly in their pinned images, docker-executor
  shape, including buildah vfs/chroot); act needs the host docker socket
  exposed for the fallback jobs (sast, sca, secrets, grype-db run
  `docker run` on the runner) and synthesizes GITHUB_TOKEN (no local
  ghcr.io push — the local registry covers it).
- gitlab-ci-local may warn on unsupported keys (`workflow: auto_cancel`) —
  measure, document.

## Change 1 — local pipeline emulation (both providers)

New capability work; modifies `build-toolchain` requirements. No production
code, no gate logic change, no provider YAML change.

- mise/pnpm pins: act (aqua, checksums), gitlab-ci-local (devDependency or
  aqua), the pinned local registry image (registry:2 @ sha256, in
  `ci/tool-images.env`), act runner image (same file).
- Thin POSIX-sh wrappers under `ci/` (e.g. `ci/local-gitlab.sh`,
  `ci/local-github.sh`): fail-closed guards naming what is missing (docker
  present and reachable, pinned versions resolved), compose the emulator
  invocation (job selection passthrough, variable overrides for the local
  registry: CI_REGISTRY=localhost:5000, CI_REGISTRY_IMAGE=localhost:5000/
  <name>, dummy user/password), start/stop the ephemeral registry container,
  expose the host docker socket to act for the fallback jobs. No gate policy
  of their own — the same thin-wrapper category as `run-*.sh`.
- pnpm scripts: `ci:local` (GitLab), `ci:local:gh` (GitHub), optional job
  names as arguments (default: all jobs).
- Tests: hermetic pytest coverage of the wrappers' guards (stub docker /
  stub emulator on PATH), same pattern as the existing image-build wrapper's
  tests. The emulator runs themselves are dev commands, never hermetic
  tests (they pull images and need docker — documented boundary).
- README: the local-verification story (three layers: gate logic via
  local.py, adapter structure via wiring suites + now locally via emulation,
  platform facts via real runs), the fidelity boundary per emulator, pin
  refresh for the new pins.

## Change 2 — GitHub package stage (docker-build port)

Modifies `build-toolchain`; adapter-only plus its wiring enforcement.

- New `.github/workflows/package.yml`, job `docker-build`, running
  `ci/run-docker-build.sh` unchanged: `needs: []` (starts at run start, the
  GitLab twin), no gate flags or thresholds inline.
- Hosting form is the open platform question: `container:` job on the pinned
  BUILDAH_IMAGE with vfs/chroot (GitLab's form), or the measured fallback
  (docker run on the runner, possibly --privileged) if nested buildah fails
  on the GitHub runner. One real run freezes the form, exactly as check and
  build did.
- Env mapping and permissions per decision 3. `permissions: packages: write`
  at the job level only; fork PRs fail closed (documented behavior).
- Digest handoff: `reports/image-digest.txt` and `reports/image.env` as
  named artifacts (the dotenv-contract-as-artifact pattern; consumers use
  `ci/load-contract.sh`). The future secure-stage change consumes them.
- Wiring suite: add the (package.yml, ci/templates/package.yml, jobs)
  descriptor to `test/gates/test_github_adapter_wiring.py`; the semgrep
  image-pinning rule and the lefthook schema check already glob
  `.github/workflows/*.yml` — covered for free.
- Cleanup: remove the temporary "Show the database directory before the
  upload" diagnostic step from `.github/workflows/build.yml` (grype-db).
- README: package joins the GitHub adapter section (job-for-job parity, the
  registry target and its ephemeral credential, the fork-PR behavior, the
  digest-refresh procedure now naming the new places), and the deferral
  sentence shrinks to `secure` only.
- Verification: local emulation run (change 1) + one real GitHub run
  measured and frozen in comments/design, per project precedent.

## Out of scope (both changes)

- The `secure` stage on GitHub (cbom, sbom, vex, sign, promote) — the next
  change after these two, same pattern.
- Any change to gate logic, verdicts, blocking policy, or any
  `ci/gates/` module.
- Any change to `ci/run-docker-build.sh` (byte-for-byte reuse is the spec
  requirement: "A second adapter reuses the same wrappers... unchanged").
- Any repository secret; any long-lived registry credential.
- Product code, API routes (nothing BREAKING), Dockerfile, migrations.
- Wiring the emulators into hooks (hooks stay fast).

## Authoring notes (now captured)

- The per-artifact rules of `openspec/config.yaml` were applied: the
  proposals state out-of-scope explicitly; the designs name every pin and
  its update path, the provider adapter boundary, rejected alternatives,
  and the fidelity boundary; the tasks are single red-green-refactor
  increments, each verifiable by a named command, with deliberately bad
  samples in the guard tasks.
- Captured change ids: `openspec/changes/add-local-pipeline-emulation`
  (apply first) and
  `openspec/changes/add-github-actions-package-pipeline` (applies second;
  its local-verification task uses change 1's emulation entry).
- Key files read while planning: `.gitlab-ci.yml`,
  `ci/templates/{check,build,package,secure}.yml`,
  `.github/workflows/{check,build}.yml`, `ci/run-docker-build.sh`,
  `ci/gates/local.py`, `ci/gates/check_digests.py`, `ci/load-contract.sh`,
  `mise.toml`, `ci/tool-images.env`, `lefthook.yml`,
  `test/gates/test_github_adapter_wiring.py`,
  `test/gates/test_docker_build.py`, `README.md` ("CI pipeline (GitHub
  Actions)", "Refreshing the GitHub adapter's pins"), and the archived
  changes `2026-12-04-add-github-actions-{check,build}-pipeline` (the
  adapter patterns and their measured-facts precedent).
