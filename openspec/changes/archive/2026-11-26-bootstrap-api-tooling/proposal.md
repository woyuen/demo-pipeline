# Proposal

## Why

The repository currently contains only process artifacts (`AGENTS.md`,
`.editorconfig`, `.gitignore`, `opencode.jsonc`, `openspec/`). There is no
application code, no package manifest, no test harness, and no local
security tooling. Every following change (auth, notes, admin routes, the whole
supply-chain pipeline) needs a base it can rely on: a strict TypeScript/ESM
build, one fixed command surface (`pnpm lint|typecheck|test|build|start`), a
test-first harness, a local hook gate that runs the same security tools as CI,
and a minimal HTTP surface that proves the wiring works end to end. The project
context makes this bootstrap its own first change, delivered TDD-style with a
trivial green test before any feature exists.

## What Changes

- Create the pnpm project: `package.json` (`"type": "module"`,
  `engines.node` fixed to the Node 26 major), committed `pnpm-lock.yaml`,
  `.npmrc` hardening (no floating ranges, no install scripts,
  `engine-strict`). Every tool is pinned to its latest stable release and
  verified to run on Node 26 (design D14).
- TypeScript strict/ESM tooling: `tsconfig.json` (NodeNext, `erasableSyntaxOnly`,
  no emit for checking), `tsconfig.build.json` (emit to `dist/`), Biome for
  lint/format, Vitest for tests.
- One unified command surface (`lint`, `typecheck`, `test`, `build`, `start`,
  `serve`) — the only way any automation may call the tools. `start` is the
  local development watch server running the TypeScript sources; `serve` runs
  the compiled artifact.
- A minimal Express app: `GET /health` returning a machine-readable readiness
  body and a 503 when the process is not ready; helmet baseline headers; a
  provider-agnostic server entry point reading `PORT` (default `3000`) and
  `NODE_ENV` (default `development`) from the environment at runtime.
- First hermetic tests: a unit test of the readiness provider and a supertest
  test against the express app (no spawned HTTP process).
- Production **distroless** Dockerfile: digest-pinned build stage where
  dependencies are installed and compiled, and a digest-pinned, non-root
  `gcr.io/distroless/nodejs26-debian12` runtime that runs the compiled server
  with the Node binary directly (no shell, no package manager). Plus a
  compiled `healthcheck` probe and `.dockerignore`. The image runs the same
  `pnpm build` output as local `pnpm start`.
- Migrations skeleton: ordered, forward-only SQL files in `migrations/`, a
  single documented migration tracking table (`schema_migrations`), and the
  `db:migrate` script interface. No table of the notes domain is created here.
- Local hook gate (lefthook). Scanners run as local binaries pinned through
  mise (`mise.toml`, version + digest where the backend supports it); docker
  images are CI-only:
  - `pnpm hook:pre-commit`: staged `pnpm lint` and `pnpm typecheck`,
    `ci/secrets.sh staged`, `ci/sast.sh staged`.
  - `pnpm hook:pre-push`: `pnpm lint`, `pnpm typecheck`, `pnpm test`,
    `ci/secrets.sh all`, `ci/sast.sh all`.
  - `ci/` provider-agnostic POSIX scripts, kept deliberately simple.
  - `ci/tool-images.env` remains the single digest source for the CI scanner
    images; `ci/check-digests.sh` validates it and the `Dockerfile` pins.
  - Kingfisher secret scanning performs no outbound call (live validation
    disabled) and writes SARIF; Semgrep SAST scans with rule groups named in a
    committed configuration file, downloaded from the official semgrep-rules
    repository at a digest with a shared developer/CI cache refreshed at most
    every 3 days.
- `README.md` describing the command surface, the hook gate, and how to run
  the container.
- **Committed** `.env.example` (placeholders only) documenting the runtime
  environment keys this change consumes: `NODE_ENV`, `PORT`.

No public API route exists today, so there is no **BREAKING** change.

## Capabilities

### New Capabilities

- `service-health`: readiness contract. `GET /health` returns HTTP 200 with
  `{"status":"ok"}` when the process is ready to serve traffic, and HTTP 503
  with `{"status":"unavailable"}` otherwise; the response carries
  `Content-Type: application/json`. The same probe is used by the container
  health check and by the future in-pipeline readiness wait before DAST.
- `build-toolchain`: command surface, hook gate and environment contract.
  Identical `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`,
  `pnpm start` behavior; hermetic test rule; runtime configuration read from
  the environment at start (never committed, hardcoded, or defaulted to a
  usable value); distroless production image running as non-root; ordered
  forward-only migrations applied idempotently; a git hook gate whose
  commands pass and fail for exactly the reasons listed below.

### Modified Capabilities

None. `openspec/specs/` is empty; no existing requirement changes.

## Pipeline scope note

Only the git hook gate and its two scanners are wired here (Semgrep,
Kingfisher), because neither needs registry access or OIDC. The CI pipeline
itself — Trivy SCA, Syft SBOM, ZAP DAST, Cosign signing, the VEX flow and the
GitLab OIDC adapter — is a separate change and is not part of this one; the
hook gate is local behavior only, so it is specified as part of
`build-toolchain` rather than as its own capability.

Each security tool names its artifact, now or at the change that introduces it:

- Kingfisher → `reports/kingfisher.sarif` (hook gate only; no outbound call,
  mise-pinned local binary).
- Semgrep → `reports/semgrep.sarif` (hook gate only; rule groups from the
  official semgrep-rules repository at a recorded digest).
- Trivy → vulnerability report (CI change).
- Syft → SBOM in SPDX and CycloneDX (CI change).
- ZAP → DAST report (CI change).
- Cosign → signatures and attestations (CI change).

## Impact

- New files: `package.json`, `pnpm-lock.yaml`, `.npmrc`, `.nvmrc`,
  `tsconfig.json`, `tsconfig.build.json`, `biome.jsonc`, `vitest.config.ts`,
  `mise.toml`, `lefthook.yml`, `Dockerfile`, `.dockerignore`, `src/**`,
  `migrations/**`, `ci/tool-images.env`, `ci/semgrep-rules.list`, `ci/*.sh`,
  `README.md`, `.env.example`.
- Modified: `.gitignore` (build, coverage, and report outputs).
- Toolchains: Node.js 26 (host `26.13.1`; image
  `gcr.io/distroless/nodejs26-debian13:nonroot@sha256:<digest>`, digest pinned
  in the `Dockerfile`) and pnpm 12 via the `packageManager` field. The hook
  scanners run as local binaries installed through mise with pinned versions
  (`semgrep`, `kingfisher`); their container images, listed in
  `ci/tool-images.env`, are reserved for CI.
