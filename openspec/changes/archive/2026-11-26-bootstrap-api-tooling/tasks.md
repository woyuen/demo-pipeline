# Tasks

## 1. Project foundation and command surface

- [x] 1.1 Create `package.json` (ESM, `engines.node ^26.13.1`, `packageManager: pnpm@12.21.0`, latest stable exact pins from design D14) and `.npmrc` (design D15); verify `pnpm install` succeeds, `pnpm-lock.yaml` is created, and every dependency's `engines` range accepts Node 26.
- [x] 1.2 Add `.nvmrc` (`26.13.1`), `tsconfig.json` (strict, NodeNext, `erasableSyntaxOnly`, `noEmit`) and `tsconfig.build.json` (emit to `dist/`); verify `pnpm typecheck` exits 0 on an empty `src/` with one placeholder module and under Node 26 `pnpm lint`, `pnpm test` and `pnpm build` all run without loader flags.
- [x] 1.3 Add `biome.jsonc`, `vitest.config.ts`, and the scripts `lint`, `format`, `typecheck`, `test`, `build`, `start` (dev watch via tsx), `serve` (compiled artifact), `db:migrate`, `hook:pre-commit`, `hook:pre-push`; verify each script exists in `package.json` and `pnpm lint` exits 0 on the scaffold.
- [x] 1.4 Extend `.gitignore` with `dist/`, `coverage/`, `reports/`, `.semgrep-cache*/`, `*.log`, `*.db`, `*.db-journal`, `*.db-wal`, `*.db-shm`; verify `git status` shows no generated artifact after `pnpm build`.

## 2. Health contract (TDD)

- [x] 2.1 RED: write `test/health.unit.test.ts` asserting `healthBody(true)` → `{"status":"ok"}` and `healthBody(false)` → `{"status":"unavailable"}`; verify `pnpm test` fails because the module does not exist.
- [x] 2.2 GREEN: implement `src/health.ts` with `healthBody`; verify `pnpm test` passes and `pnpm lint`/`pnpm typecheck` exit 0.
- [x] 2.3 RED: write `test/health.app.test.ts` using supertest against `createApp({ readiness })` with a stub provider — 200 + JSON `{"status":"ok"}` when ready, 503 + `{"status":"unavailable"}` when not ready, body has exactly one key, no listener is opened; verify the test fails.
- [x] 2.4 GREEN: implement `createApp({ readiness })` and the `GET /health` route with helmet and JSON content type; verify `pnpm test` passes.
- [x] 2.5 Implement `src/server.ts` (`dist/server.js`) reading `PORT` (default 3000) and `NODE_ENV` (default `development`) from the environment and wiring the real readiness provider; verify `pnpm build` exits 0 and `pnpm serve` serves `{"status":"ok"}` on `PORT` (with `pnpm start` as the tsx watch development runner).
- [x] 2.6 Add `README.md` sections for the command scripts, the health contract, and the local development port; verify the documented `pnpm serve` + `curl /health` instructions run as written.

## 3. Distroless image

- [x] 3.1 Write the digest guard `ci/lib.sh` (`require_cmd`, `image_for`) and `ci/check-digests.sh` validating `ci/tool-images.env` and every `Dockerfile` `FROM` line; verify it exits non-zero on a temporary bare-tag `Dockerfile` copy and 0 once operator digests are in place.
- [x] 3.2 RED: add `src/healthcheck.ts` with `test/healthcheck.unit.test.ts` — exit 0 on 200, non-zero on 503 and on connect failure, no environment value printed; verify the test fails.
- [x] 3.3 GREEN: implement `src/healthcheck.ts` compiled to `dist/healthcheck.js`; verify `pnpm test` passes and `node dist/healthcheck.js` exits 0 against a running `pnpm start` and non-zero against a closed port.
- [x] 3.4 Write `Dockerfile` (build stage `node:26.13.1-bookworm-slim@sha256:…`, `pnpm build` + `pnpm prune --prod`, distroless `gcr.io/distroless/nodejs26-debian12:<patch>@sha256:…` runtime, `USER 1000:1000`, `CMD ["dist/server.js"]`, `HEALTHCHECK CMD ["/nodejs/bin/node","dist/healthcheck.js"]`) and `.dockerignore`; verify `ci/check-digests.sh` exits 0 and `docker build` succeeds.
- [x] 3.5 Verify the image is distroless and non-root: `docker run --rm <img> /nodejs/bin/node --version` works while `sh` and `npm`/`pnpm` do not exist in the runtime image, `docker inspect` reports user `1000:1000`, and `HEALTHCHECK` is declared; verify the container reaches `healthy` within the configured interval.
- [x] 3.6 Document the image build/run, the distroless constraints (no shell, probe is `dist/healthcheck.js`) and the digest-refresh procedure in `README.md`; verify the documented commands run as written.

## 4. Migrations skeleton

- [x] 4.1 RED: write `test/migrate.unit.test.ts` with an `os.tmpdir()` database and injected fixed clock — fresh DB applies `0001_init.sql` and records it once; second run applies nothing; a new higher-prefix migration applies alone; verify the test fails.
- [x] 4.2 GREEN: implement `src/db/migrate.ts` and `migrations/0001_init.sql` (`schema_migrations(name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)`), expose `pnpm db:migrate` with `DATABASE_PATH`; verify `pnpm test` passes and re-running `pnpm db:migrate` prints "0 applied".
- [x] 4.3 Add the migration convention (naming, forward-only, tracking table) to `README.md`; verify a documented three-step example (add file, run, observe single apply) works.

## 5. Hook gate scripts

- [x] 5.1 Create `ci/tool-images.env` with operator-supplied `SEMGREP_IMAGE` and `KINGFISHER_IMAGE` (`tag@sha256:<hex>`); verify `ci/check-digests.sh` exits 0 and fails on a bare-tag entry in a temporary copy.
- [x] 5.2 Implement `ci/secrets.sh` (mise-pinned `kingfisher` binary, live validation disabled, `staged|all` mode, SARIF report at `reports/kingfisher.sarif`, per-check result line, scripts kept minimal); verify it exits 0 on clean code and exits non-zero on a temporary fixture containing a fake `ghp_` token and a PEM header (fixture removed afterwards, including the dangling git blob it leaves, which a whole-repository scan legitimately flags).
- [x] 5.3 Add the Semgrep rules configuration (`ci/semgrep-rules.list`: rule groups, official semgrep-rules repository, digest, indicative version, technology allowlist) and the download script (`ci/semgrep-rules.sh`) with a shared developer/CI cache under `.semgrep-cache/` refreshed at most every 3 days; the rules are filtered into a blocking set (security-category, ERROR, technology-matched) and an advisory set (WARNING/INFO), deduplicated by id, and written as merged JSON files for fast semgrep startup; verify a second invocation inside the TTL window serves from cache (31 blocking / 73 advisory rules at the recorded digest).
- [x] 5.4 GREEN: implement `ci/sast.sh` (mise-pinned `semgrep` binary over the downloaded blocking and advisory rule sets, SARIF at `reports/semgrep.sarif`, `staged|all`); verify `ci/sast.sh all` exits 0 on clean code (the Dockerfile bootstrap `npm install` advisory is recorded in the SARIF without blocking), exits non-zero on a temporary file with a blocking finding (`spawn(cmd, { shell: true })` — spawn-shell-true and detect-child-process), and reports advisory findings (direct-response-write, use-frozen-lockfile-npm) without blocking.
- [x] 5.5 Verify both gates fail closed: an uninstalled or misnamed scanner binary exits non-zero naming the tool (mise reports the missing pin and the gate suggests `mise install`), a malformed digest in the rules configuration exits non-zero naming the entry, and an unreachable rules source with an empty cache exits non-zero; verify `git status --short` is unchanged for tracked files after a scan.
- [x] 5.6 Add `lefthook.yml` composing the checks in parallel (pre-commit: lint, typecheck, `ci/secrets.sh staged`, `ci/sast.sh staged`; pre-push: the same over the repository plus `pnpm test`), add `pnpm hooks:install`, and document the gate (checks, blocking thresholds, reports, mise prerequisite, never bypass) in `README.md`; verify with the pinned lefthook that a staged lint error and a staged fake secret each abort a commit, a failing test aborts a push (0 refs reach the local target remote), and the README check list matches `lefthook.yml` and `package.json`.

## 6. Environment documentation and integration

- [x] 6.1 Add committed `.env.example` with placeholders for `NODE_ENV` and `PORT` only; verify `ci/secrets.sh all` reports no finding for it.
- [x] 6.2 Run `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` on the final tree and record the output; verify all four exit 0 and the suite is deterministic across two consecutive runs (16/16 tests, identical summary on both runs).
- [x] 6.3 Run `openspec validate bootstrap-api-tooling --strict`; verify it passes.

## Workflow follow-up

- Archive the change after review and after the hook gate has been observed both passing and failing on every deliberate sample (5.2, 5.4, 5.5, 5.6).
- Note the refresh cadence for Node `26.13.1`, the distroless runtime digest, pnpm `12.21.0`, the Semgrep and Kingfisher digests, and the Semgrep registry rulesets after archive.
