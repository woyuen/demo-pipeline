# Design

## Context

See `proposal.md` — Why. Constraints that shape this design:

- The repository has no application code; only process files and `openspec/`.
- `AGENTS.md` and `openspec/config.yaml` fix the stack (Node LTS, TypeScript
  strict, ESM, express, SQLite later, Zod at boundaries, supertest tests,
  pnpm-only command surface) and the security rules (never bypass hooks, never
  disable a rule, provider-agnostic `ci/` scripts, tag+digest images).
- The host runs Node `26.13.1`, pnpm `12.21.0`, Docker 29.9.3, Semgrep, Trivy
  and Syft natively; Kingfisher, Cosign and lefthook are not installed.
- Node.js 26 is the chosen runtime even though it is not yet an LTS line: the
  project targets the host version so local and container behavior match.
- pnpm 12 blocks lifecycle scripts by default (`strictDepBuilds` /
  `allowBuilds`) — relevant once `better-sqlite3` arrives.

## Goals / Non-Goals

**Goals:**
- A reproducible, pinned toolchain whose interface is exactly five pnpm scripts.
- A local hook gate that is a strict subset of CI and cannot drift (one digest file).
- A trivial, hermetic, TDD-first health contract to anchor the wiring.
- A skeleton that later changes extend instead of replacing.

**Non-Goals:**
- The CI pipeline (Trivy SCA, Syft SBOM, VEX, ZAP DAST, Cosign, GitLab OIDC
  adapter) — separate change.
- The notes/identity domain and any table beyond the migration tracking table.
- Any capability spec for the hook gate: it is developer tooling, so its
  requirements live under `build-toolchain` rather than as a product behavior.

## Decisions

### D1. Node.js 26 (pinned patch) and pnpm 12
- The host runs `26.13.1`; `package.json` declares
  `"engines": { "node": "^26.13.1" }` and `.nvmrc` pins `26.13.1`.
- Every tool must support Node 26: Vitest `5.1.1` declares
  `^22.12 || ^24 || >=26`. The earlier Node 24 fallback idea is dropped — the
  repository targets Node 26 only.
- pnpm is pinned through the `packageManager` field (`pnpm@12.21.0`, plain
  semver — pnpm 12 rejects the Corepack `+sha512` suffix). Inside the
  container build, Corepack is absent from Node 26 images, so pnpm installs at
  its exact pin with `npm install --global pnpm@12.21.0`.
- *Alternative rejected*: Node 24 LTS — the operator chose Node 26 to match
  the host and the distroless image line.
- Runtime implication recorded: Node 26 strips TypeScript types natively; the
  source stays erasable (`erasableSyntaxOnly`) so tests could run without a
  transform step, while production still runs the compiled `dist/` artifact.

### D2. Two tsconfigs, no emit for checking
- `tsconfig.json`: `module`/`moduleResolution` `NodeNext`, `target ES2023`,
  `strict`, `verbatimModuleSyntax`, `erasableSyntaxOnly`, `noUncheckedIndexedAccess`,
  `isolatedModules`, `declaration false`, `noEmit true`; includes `src`, `test`,
  config files.
- `tsconfig.build.json` extends it, `noEmit false`, `rootDir src`, `outDir dist`,
  excludes tests.
- Scripts: `pnpm typecheck` → noEmit config; `pnpm build` → emits then a
  typecheck of the build config.
- *Alternative rejected*: `tsx`/`ts-node` in tests — Vitest transforms TS
  directly and needs no loader, and `tsx` would add a runtime tool to maintain.
- *Alternative rejected*: running tests on Node's native type stripping with
  `node --test` — Vitest is the project's pinned harness and covers the app,
  coverage and watch workflows in one command.
- *Update (operator decision, 2026-11-26)*: `tsx watch` is the `pnpm start`
  development runner. Node 26's native type stripping cannot resolve NodeNext
  `.js` specifiers against `.ts` sources; production still runs the compiled
  artifact via `pnpm serve`, so tsx never ships in the runtime path.

### D3. Biome for lint and format
- One `biome.jsonc` (operator decision, 2026-11-26: renamed from
  `biome.json`), recommended rules, 2-space indent (matches
  `.editorconfig`), `javascript.formatter.quoteStyle: single` and
  `semicolons: asNeeded`.
- `pnpm lint` = format check + lint; `pnpm format` writes.
- *Alternative rejected*: ESLint — more configuration and plugins for the same
  outcome here; Biome is the context's stated linter.

### D4. App factory with injected readiness provider
- `createApp({ readiness })` returns the express app; the readiness provider is
  a `() => boolean`. Tests build the app with a stub provider and call it
  through supertest **without** `app.listen` (no socket).
- `server.ts` composes the real provider and `listen(PORT)`. Routing lives under
  an `/v1` router placeholder so domain routes land later without moving
  `/health` (health stays unversioned for probes).
- *Alternative rejected*: a global mutable "ready" flag — shared state across
  tests breaks hermeticity.

### D5. Health payload and status mapping
- Body is produced by a pure function `healthBody(ready)` → `{status:"ok"}` /
  `{status:"unavailable"}`; the route is a thin mapping (200/503). This makes
  the contract unit-testable without HTTP and keeps the supertest test about
  wiring.
- `helmet()` baseline headers on every response, JSON content type forced.

### D6. Container: multi-stage, distroless runtime, digest-pinned
- Build stage `node:26.13.1-bookworm-slim@sha256:<digest>`: enable Corepack,
  `pnpm install --frozen-lockfile`, `pnpm build`, `pnpm prune --prod`, copy
  production `node_modules` into a staging directory with `install -Dm755`.
- Runtime stage `gcr.io/distroless/nodejs26-debian12:<patch>@sha256:<digest>`:
  `USER 1000:1000` (distroless `nonroot`), `WORKDIR /app`, copies `dist/`,
  `node_modules/`, `migrations/`, `healthcheck.mjs`, `package.json`; entrypoint
  is the image's Node binary: `CMD ["dist/server.js"]` (no shell, no pnpm).
- Because distroless has no `HEALTHCHECK` shell, the probe is a compiled
  `dist/healthcheck.js` run by the Node binary with `HEALTHCHECK CMD ["/nodejs/bin/node","dist/healthcheck.js"]`;
  it reads `PORT` (default 3000), performs one `GET /health`, exits 0 only on
  200, prints only status text.
- `pnpm serve` therefore means `node dist/server.js`; the container bypasses
  pnpm but runs the exact `pnpm build` output, so the artifact is identical.
  `pnpm start` is the tsx watch development runner (D2 update) and is never
  used inside the image.
- `Dockerfile` holds the only digest pair outside `ci/tool-images.env`
  (`node` build stage, distroless runtime); `ci/check-digests.sh` validates it.
- *Alternative rejected*: `bookworm-slim` runtime — rejected by the operator;
  larger attack surface and a shell in the runtime image.

### D7. Migrations: SQL files + tiny runner interface
- `migrations/0001_init.sql` creates `schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)`.
- The runner (`src/db/migrate.ts`, exposed as `pnpm db:migrate`) opens a path
  from `DATABASE_PATH`, reads `migrations/*.sql` sorted, applies missing ones in
  a transaction each, inserts name + injected ISO timestamp.
- Clock is injected into the runner; the test supplies a fixed clock and an
  `os.tmpdir()` database per test, deleted afterwards.
- `better-sqlite3` is deferred to the first change that needs a table; the
  runner test starts with the tracking table only.
- *Alternative rejected*: an ORM/migration library — hides SQL and adds a
  dependency the demo does not need.

### D8. Hook gate: parallel composition in `lefthook.yml`
- `lefthook.yml` lists the checks directly (operator decision, 2026-11-26);
  lefthook runs them **in parallel**, so the gate takes as long as its slowest
  check and every check streams its own progress line, result line and
  duration:
  - pre-commit: `pnpm lint`, `pnpm typecheck`, `ci/secrets.sh staged`,
    `ci/sast.sh staged`.
  - pre-push: the same checks over the whole repository plus `pnpm test`.
- The earlier single-gate composition (`pnpm hook:pre-commit`) is dropped;
  the checks themselves remain pnpm scripts and provider-agnostic `ci/`
  scripts, so CI keeps calling the same units.
- Staged snapshots are per-gate (`reports/staged-scan-secrets`,
  `reports/staged-scan-sast`) because the two scanners snapshot concurrently.
- Scanners run as **local binaries pinned through `mise.toml`** (operator
  decision, 2026-11-26): no container mounts in hooks; container images are
  CI-only. Scripts stay as simple as possible — one invocation, one report, no
  unnecessary conditionals.
- `ci/secrets.sh` invokes the pinned `kingfisher` binary with live validation
  disabled (no outbound call) and writes SARIF; `ci/sast.sh` invokes the
  pinned `semgrep` binary over the rule groups fetched by the rules download
  script (D16) and writes SARIF.
- Blocking policy: Kingfisher any reportable finding → non-zero; Semgrep
  blocks on its **blocking rule set** — security-category, ERROR-severity
  rules matched to this stack — and reports its **advisory rule set**
  (WARNING/INFO) without blocking; every finding is recorded in the SARIF
  report.
- A missing pinned binary or an unresolvable rules source is a gate failure
  rather than a silent skip.
- *Alternative rejected*: running scanners via container mounts in hooks —
  docker images remain CI-only.
- *Alternative rejected*: sequential `&&` composition inside one pnpm script —
  no parallelism and no per-check feedback.

### D9. Pinned scanner tooling: two layers
- **Local hooks**: `mise.toml` pins the `semgrep` and `kingfisher` binaries
  with a version and, where the installation backend supports it, a digest
  (operator decision, 2026-11-26).
- **CI**: `ci/tool-images.env` (`SEMGREP_IMAGE=<tag>@sha256:<hex>`,
  `KINGFISHER_IMAGE=...`) pins the container images; the `Dockerfile` keeps its
  two digests as `ARG` values above each `FROM`, documented as operator-supplied
  pins. `ci/check-digests.sh` validates the env file and every Dockerfile
  `FROM` line; it is a CI prerequisite, not a hook step.
- The Semgrep rules digest lives in the Semgrep rules configuration (D16),
  never inline in a script; no image digest literal appears in scripts, hook
  definitions or package scripts.
- Update procedure documented in `README.md`: bump the pin, resolve the digest,
  re-run the gates it feeds.

### D13. No CI adapter in this change
- This change wires hooks only. The `ci/` scripts are already
  provider-agnostic so the future GitLab adapter stays thin, but no pipeline
  YAML is authored here; `ci/` contains only what the hooks call plus
  `check-digests.sh` and `lib.sh`.

### D14. Version pins (as of 2026-11-26, verified on the registry)
| Dependency | Pin | Node 26 support | Update |
|---|---|---|---|
| Node | `26.13.1` (`.nvmrc`, `engines`, build stage tag) | target runtime | on patch/security release |
| Distroless runtime | `nodejs26-debian13:nonroot` tag + digest (operator; the `-debian12` line is deprecated and has no Node 26 repo) | matches Node 26 | explicit bump |
| pnpm | `12.21.0` via `packageManager` | runs on 26.13.1 | monthly, reviewable |
| TypeScript | `7.0.2` (latest stable) | `engines >=16.20` | per minor, lockfile |
| Vitest | `5.1.1` (latest stable ≥ 7 days) | `engines ^22.12 \|\| ^24 \|\| >=26` | per minor |
| tsx | `4.23.15` (`pnpm start` dev watch runner) | `engines >=18` | per minor |
| express | `5.3.0` (latest) | `engines >=18` | per minor |
| helmet | `8.3.0` (latest stable; missing from the first draft of this table) | `engines >=18` | per minor |
| supertest | `7.3.2` (latest) | `engines >=14.18` | per minor |
| Zod | `4.6.7` (latest) | no `engines` constraint | per minor |
| @types/express | `5.0.6` (types only) | n/a | with express |
| @types/supertest | `7.2.1` (types only) | n/a | with supertest |
| @biomejs/biome | `2.6.8` (latest stable ≥ 7 days) | `engines >=14.21.3` | per minor |
| lefthook | `2.2.2` (latest stable ≥ 7 days) | standalone Go binary, no Node runtime | per minor |
| @types/node | `26.6.6` (tracks Node 26; latest stable ≥ 7 days) | n/a | with Node |
| semgrep binary (local hooks) | mise.toml pin, version + digest where supported | mise-managed | explicit bump |
| kingfisher binary (local hooks) | mise.toml pin, version + digest where supported | mise-managed | explicit bump |
| Semgrep rules | semgrep-rules repo at a digest recorded in the rules configuration; cache refreshed at most every 3 days | n/a | explicit bump |
| Semgrep image (CI) | tag + digest in `ci/tool-images.env` (operator) | container, host-independent | explicit bump |
| Kingfisher image (CI) | tag + digest in `ci/tool-images.env` (operator) | container, host-independent | explicit bump |

All npm versions are exact (`save-exact`). `minimumReleaseAge: 10080` (7 days)
IS in effect (operator decision, 2026-11-26, amending the first draft of this
table): four `latest stable` pins published within the window were downgraded
to the newest release older than seven days (`@biomejs/biome 2.6.8`,
`vitest 5.1.1`, `lefthook 2.2.2`, `@types/node 26.6.6`); they can be bumped as
reviewed updates once they age out. Each pin is verified against its
`engines.node` range before being written.

### D15. Dependency-install hardening (amended for pnpm 12)
pnpm 12 reads these settings from `pnpm-workspace.yaml`, not from `.npmrc`
(only auth/registry/TLS/proxy are read from `.npmrc` anymore): `saveExact`,
`engineStrict`, `strictDepBuilds` (default true, written explicitly),
`minimumReleaseAge: 10080` (operator decision, see D14) and `allowBuilds`.
`allowBuilds` records explicit rulings: `lefthook: false` (hooks installed
explicitly via `pnpm hooks:install`) and `esbuild: false` (platform binary
ships as an optional dependency). Native deps (better-sqlite3) will opt in
through `allowBuilds` in a later change. `.npmrc` is kept as a documented
pointer for npm-compatible tooling and carries no policy.

### D16. Semgrep rules (operator decision, 2026-11-26)
- A dedicated download script fetches the rule groups named in a committed
  configuration file from the official semgrep-rules repository
  (github.com/semgrep/semgrep-rules), pinned by digest (commit SHA) with an
  indicative version recorded when one exists.
- The cache lives under `.semgrep-cache/` (gitignored), is shared between
  developers and CI, and is refreshed at most every 3 days for a floating
  pin; a pinned digest is used until the operator bumps it.
- Downloaded rules are filtered into two sets, per the operator's anti-noise
  policy:
  - **blocking** — `metadata.category: security`, severity ERROR, and the
    rule's declared technology intersects the allowlist in the configuration
    file (`nodejs`, `node.js`, `express`, `typescript`, `javascript`, `jwt`,
    `postgres`, `mysql`, `sqlite`, `docker`, `dockerfile`); run with
    `--error`, any finding blocks.
  - **advisory** — security-category WARNING/INFO rules, technology-matched;
    reported in the SARIF without blocking.
  The OSS rules rarely carry `subcategory`/`confidence` metadata (that is
  registry-Pro vocabulary), so severity and category stand in for the
  operator's `vuln`/`HIGH` intent; the split keeps react/vue/browser/electron
  rules and the repository's own example fixtures out of the gate.
- Each filtered set is written as **one merged JSON file**
  (`blocking/rules.json`, `advisory/rules.json`): semgrep loads JSON far
  faster than YAML, halving the gate's scan time. Rules sharing an id across
  source files (jose vs jsonwebtoken variants) are disambiguated with a
  numeric suffix so semgrep's per-id dedup cannot silently drop patterns.
- No project-authored rules: the earlier draft's custom rules, fixtures and
  self-test are dropped. Rule content follows the semgrep-rules state at the
  recorded digest.
- *Alternative rejected*: fetching `p/<name>` rulesets from semgrep.dev at
  scan time (content follows the registry, no digest), and vendoring rules
  into the repository (operator chose a digest-pinned download).

## Risks / Trade-offs

- [Node 26 is not LTS] → everything is verified against Node 26 `engines`
  ranges; moving to a Node 26 LTS line later is the same major and touches only
  the patch pins (`engines`, `.nvmrc`, image tags).
- [Distroless has no shell] → no `HEALTHCHECK` shell form, no `pnpm serve`
  wrapper inside the image, no `id`/`sh` for debugging; the probe is a compiled
  Node script and debugging relies on `docker logs`/`kubectl debug` with an
  ephemeral shell image.
- [Distroless line moved to `nodejs26-debian13`] → the design's `-debian12`
  tag does not exist for Node 26; the operator-pinned runtime is
  `nodejs26-debian13:nonroot@sha256:<digest>`, validated by
  `ci/check-digests.sh`.
- [Digests supplied by the operator] → the CI gate fails closed until
  `ci/tool-images.env` and the `Dockerfile` pins are filled; nothing silently
  uses a floating tag.
- [Local scanner binaries via mise] → hooks depend on `mise.toml` pins being
  installed on the developer machine; a missing binary is a gate failure that
  names the tool, never a silent skip. CI keeps digest-pinned images.
- [TypeScript 7.0.2 + `erasableSyntaxOnly`] → some patterns (enums, parameter
  properties) are unavailable; acceptable for a small codebase, and it keeps the
  code runnable by Node's own type stripping.
- [pnpm 12 default script blocking] → `better-sqlite3` will need an explicit
  `onlyBuiltDependencies` entry; recorded here so the DB change does not surprise.
- [Latest-only pins, no release-age delay] → a just-published broken release is
  installable; mitigated by exact pins in `pnpm-lock.yaml`, reviewable bumps, and
  `pnpm test`/`pnpm build` in the hook gate.

## Migration Plan

- Single atomic change: scaffolding only; no deployed service exists, so no
  rollback beyond reverting `dist/`/image builds.
- Order: package/manifest → tooling configs → red health test → green app →
  distroless Docker → migrations skeleton → `ci/` scripts → hooks → docs.

## Open Questions

- ~~Exact distroless `nodejs26-debian12` patch tag and its digest, plus the
  Semgrep and Kingfisher tags and digests~~: resolved at apply time — the
  distroless Node 26 line exists only as `nodejs26-debian13` (`nonroot` tag;
  the `-debian12` line is deprecated and has no `nodejs26` repo), with all
  four digests resolved from the registries and recorded in the `Dockerfile`
  and `ci/tool-images.env`.
- ~~Whether the Semgrep registry ruleset should be vendored into the repo so
  the hook gate runs fully offline~~: decided by the operator — no vendoring;
  the gate runs online for Semgrep (see D16).
