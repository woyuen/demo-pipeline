# demo-pipeline

A deliberately small Node.js/TypeScript API for private notes, built to
demonstrate a secure software supply chain end to end. Product code stays
minimal; the pipeline, its gates, and the security behaviors they prove are the
deliverable.

Toolchain: Node.js 26 (`.nvmrc` pins `26.13.1`), pnpm 12 via the
`packageManager` field, TypeScript strict with ES modules, Biome for
lint/format (config in `biome.jsonc`), Vitest for tests. The hook scanners run
as local binaries pinned through mise (`mise.toml`); container images are
CI-only.

## Commands

The only supported interface is the pnpm scripts below. Documentation, hooks,
and CI call these scripts — never the underlying tools directly.

| Command           | Behavior                                                |
| ----------------- | ------------------------------------------------------- |
| `pnpm lint`       | Biome check: format verification plus lint rules        |
| `pnpm typecheck`  | TypeScript strict check; emits nothing                  |
| `pnpm test`       | Vitest run; hermetic (offline, in-process, no listener) |
| `pnpm test:shell` | ShellSpec run over `spec/` (the `ci/` shell scripts)    |
| `pnpm build`      | Compiles the production artifact into `dist/`           |
| `pnpm start`      | Development watch server running the TypeScript sources |
| `pnpm serve`      | Runs the built artifact (`node dist/server.js`)         |

`pnpm format` writes formatting instead of only checking it.

## Git hooks (lefthook)

Commits and pushes are gated by lefthook. `lefthook.yml` composes the checks
and runs them **in parallel**, so the gate takes as long as its slowest check
and every check streams its own progress and result. Install the hooks once
per clone:

```sh
pnpm hooks:install
```

- `pre-commit` (every commit), in parallel: `pnpm lint`, `pnpm typecheck`,
  the secret scan over the exact staged content (`ci/secrets.sh --staged`),
  the static analysis over the staged files (`ci/sast.sh {staged_files}`),
  and — when a `*gitlab-ci*.yml` file is staged — its GitLab CI schema check
  (`check-jsonschema --builtin-schema vendor.gitlab-ci`).
- `pre-push` (every push), in parallel: the same checks diff-aware plus
  `pnpm test`. Both gates receive `BASELINE_COMMIT`, resolved locally by
  `ci/baseline-commit.sh` (merge-base of `origin/main` and `HEAD`) — the
  baseline that CI platforms provide for free (e.g. GitLab's
  `CI_MERGE_REQUEST_DIFF_BASE_SHA` on MR pipelines) but a local clone does
  not. Findings are then reported only on changed code; when no baseline
  resolves, the gates scan everything instead: full git history for secrets,
  whole tree for static analysis.
- Legacy adoption is the diff scan's job: with `BASELINE_COMMIT` set, old
  code passes and only findings on changed code block — no extra option
  needed.
- Blocking policy: one rule set, one scan; what is reported blocks by
  default. `SAST_BLOCKING=false` / `SECRETS_BLOCKING=false` go one step
  further and record findings without failing (observe-only — e.g. the first
  days of an adoption, or dashboards). Set them per context (inline in the
  `lefthook.yml` run line, or the CI job environment). This repository keeps
  the defaults (blocking).
- The gates are plain scripts that only rely on the scanner binary, git and a
  POSIX shell, so pipelines import them as-is inside the official images.
  GitLab: `image: semgrep/semgrep:1.187.0@sha256:0c8dfa…` and
  `script: ci/sast.sh` (with `BASELINE_COMMIT:
  $CI_MERGE_REQUEST_DIFF_BASE_SHA` on MR pipelines); GitHub: the same scan
  plus `github/codeql-action/upload-sarif` with `reports/semgrep.sarif`.
- Reports: `reports/kingfisher.sarif`, `reports/semgrep.sarif` (gitignored) —
  the same files CI uploads as artifacts.
- Scan scope: the secret scan skips the paths listed in the committed
  `.kingfisherignore` at the repository root — one glob per line, `#` comments
  and blank lines ignored. Write a bare path without a trailing slash
  (`reports`, not `reports/`); Kingfisher matches whole path components and
  never reads `.gitignore`. The file is the only source of the scan scope, and
  a missing or empty file fails the gate instead of scanning the whole
  checkout, so a credential the environment writes (the CI runner's clone
  credential in `.git/config`) never blocks a pipeline.
- Never bypass the gate: `--no-verify` and skipping a scan are not acceptable
  ways to get green. Fix the cause.

The scanners are local binaries pinned through `mise.toml` (`semgrep`,
`kingfisher`, `check-jsonschema`, `shellspec`) — run `mise install` after
cloning. The secret scanner makes no
outbound call (live validation disabled); the Semgrep rules are downloaded
once from the official semgrep-rules repository at the digest recorded in
`ci/semgrep-rules.list` and cached in `.semgrep-cache/` (shared with CI,
refreshed at most every 3 days). Container images are CI-only.

## CI pipeline (GitLab)

`.gitlab-ci.yml` is a thin provider adapter: every job body is a single call
to a `pnpm` script or a `ci/` script, so local and CI run the same commands.
Four ordered stages:

| Stage     | Real jobs now                                        | Deferred (never scheduled)               |
| --------- | ---------------------------------------------------- | ---------------------------------------- |
| `check`   | `lint`, `secrets`, `check-digests`, `iac`, `vuln-db` | —                                        |
| `build`   | `build`, `test`, `sast`, `sca`                       | —                                        |
| `package` | —                                                    | `docker-build` (pushed image digest)     |
| `secure`  | —                                                    | `container-scan`, `dast`, `supply-chain` |

- The secret and analysis jobs run over the changes since a baseline:
  `BASELINE_COMMIT="$(ci/baseline-commit.sh)" ci/secrets.sh` / `ci/sast.sh`.
  On a merge-request pipeline the baseline is `CI_MERGE_REQUEST_DIFF_BASE_SHA`;
  otherwise the trunk merge-base; when none resolves the scan covers
  everything. An all-zero commit id is never used.
- `sca` runs `ci/sca.sh`: a Trivy dependency scan of the graph declared by
  the committed lockfile and manifest. `iac` runs `ci/iac.sh`: a Trivy
  configuration scan (`trivy config`) over the build and deployment
  configuration shipped with the build — the container build definition, the
  pipeline definitions and the SQL migration files are inside the scan scope;
  the pinned Trivy rule set detects Dockerfile, Kubernetes, Terraform,
  CloudFormation, Helm and Ansible formats (the migration SQL produces no
  findings under it). Documentation (`*.md`), tooling caches and generated
  outputs are outside the scan scope. Both block on
  CRITICAL/HIGH findings (`TRIVY_BLOCKING_SEVERITY`, one shared threshold)
  that no VEX statement justifies (`VEX_FILE`; a configured path that does
  not exist fails closed), report MEDIUM/LOW without blocking, and treat a
  scan that could not run as an error that blocks in every mode. Each writes
  a full-severity JSON (`reports/trivy-sca.json`, `reports/trivy-iac.json`)
  plus the published SARIF.
- `vuln-db` prefetches the Trivy vulnerability database into `.trivycache/`,
  cached for 18 hours (`ci/vuln-db.sh`: a stamp beside the database marks the
  last download; older or missing means download). `sca` declares the same
  `trivy-db` cache with a pull-only policy, consumes it through
  `TRIVY_CACHE_DIR` with `--skip-db-update`, and fails closed when the cache
  holds no database — a scan that could not run never passes as clean. The
  `iac` scan needs no database.
- Both Trivy gates read their exclusion list from the committed
  `.trivyignore` at the repository root and pass it explicitly to every scan
  (`--ignorefile`): one entry per line (a `CVE-…` or misconfiguration check
  id), `#` comments and blank lines allowed, every entry with its
  justification beside it. An empty file is valid (nothing ignored); a
  missing file fails both gates instead of scanning unfiltered, and the
  gates carry no ignore entry of their own.
- `reports/kingfisher.sarif`, `reports/semgrep.sarif`, `reports/trivy-sca.sarif`
  and `reports/trivy-iac.sarif` are published as artifacts even on failure,
  so a failing gate keeps its evidence.
- `check-digests` runs `ci/check-digests.sh` over the pinned image file and the
  Dockerfile base images: a bare tag fails the pipeline.
- The pipeline's own `image:` lines must be `tag@sha256` or a `$VAR`; a
  repository-owned Semgrep rule (`ci/semgrep/pipeline-images.yml`, added as a
  second config to the SAST gate) fails the scan on a bare or floating tag.
- Deferred jobs are declared in their final stage with `rules: [{ when: never }]`
  and a TODO naming their future artifact, so they never run and never fail a
  green pipeline. Their tool images — everything the container build, the
  container scan, DAST and the supply-chain jobs will need — are not yet
  pinned in `ci/tool-images.env`; Trivy is pinned there for the real `sca`
  and `iac` jobs (the future `container-scan` job will reuse the same
  reference).
- The adapter is schema-checked in `pre-commit` (staged `*gitlab-ci*.yml`), so
  a malformed pipeline is caught before it reaches the provider.
- Node jobs (`lint`, `build`, `test`) extend a hidden `.node` template that
  installs the pinned pnpm and runs a frozen `pnpm ci` against the committed
  lockfile, caching the store across pipelines. The scanner and shell-only
  guard jobs (`secrets`, `sast`, `iac`, `sca`, `vuln-db`, `check-digests`)
  do not extend it, so they never install Node dependencies.

## Health contract

The API exposes `GET /health` without authentication:

- HTTP `200` with exactly the body `{"status":"ok"}` when the process is ready
  to serve traffic;
- HTTP `503` with exactly the body `{"status":"unavailable"}` when it is not,
  so orchestrators can distinguish "not ready" from "not running";
- `Content-Type: application/json`, and the body carries exactly one key —
  no configuration, hostnames, or versions.

## Local development

Runtime configuration comes from the environment at start time: `PORT`
selects the TCP port (default `3000`) and `NODE_ENV` is echoed for logging
(default `development`). Start and probe the service:

```sh
pnpm build
pnpm serve
curl -i http://127.0.0.1:3000/health
```

`pnpm serve` fails if `dist/` is missing; run `pnpm build` first. For local
development with restart on file change, run `pnpm start` instead — it serves
the TypeScript sources directly and never needs `dist/`.

## Migrations

Schema changes are ordered, forward-only SQL files in `migrations/`:

- **Naming**: `NNNN_description.sql` with a zero-padded numeric prefix
  (`0001_init.sql`); migrations apply in ascending order of that prefix.
- **Forward-only**: never edit or delete an applied migration. To change the
  schema, add a new file with a higher prefix.
- **Tracking**: the `schema_migrations` table records each applied file name
  once with the application timestamp; re-running the command is idempotent.
  `0001_init.sql` creates the tracking table itself.
- **Command**: `pnpm db:migrate` runs the compiled runner and requires
  `DATABASE_PATH` (path to the SQLite file) from the environment; it prints
  how many migrations were applied.

Three-step example:

```sh
# 1. Add a migration file (never edit an older one).
cat > migrations/0002_example.sql <<'SQL'
CREATE TABLE example (
  id INTEGER PRIMARY KEY
);
SQL

# 2. Apply it.
DATABASE_PATH=/tmp/example.db pnpm db:migrate   # -> 1 applied

# 3. Re-run: nothing is applied twice.
DATABASE_PATH=/tmp/example.db pnpm db:migrate   # -> 0 applied
```

## Container image

The production image is multi-stage and digest-pinned end to end: dependencies
are installed and the artifact compiled in a pinned
`node:26.13.1-bookworm-slim` build stage, and the runtime is a pinned distroless
`gcr.io/distroless/nodejs26-debian13:nonroot` image — no shell, no package
manager, running as uid `1000:1000`.

```sh
docker build -t demo-pipeline:bootstrap .
docker run --rm -p 127.0.0.1:3000:3000 demo-pipeline:bootstrap
curl -i http://127.0.0.1:3000/health
```

Runtime configuration is read from the environment at start, so pass it to the
container: `docker run -e PORT=3000 -e NODE_ENV=production …`.

Distroless constraints to know before debugging:

- The image entrypoint is `/nodejs/bin/node`; `docker run <img> <script>` runs
  the script with Node, and there is no shell to exec into (`sh`, `npm`, and
  `pnpm` do not exist in the runtime image).
- The container health check is the compiled probe:
  `HEALTHCHECK CMD ["/nodejs/bin/node", "dist/healthcheck.js"]`, which exits 0
  only on HTTP 200 from `GET /health` and never prints environment values.
- Debugging relies on `docker logs` (the startup line and uncaught errors) or
  an ephemeral debug container attached to the running one.

### Refreshing a pinned image digest

Every base image is referenced as `tag@sha256:<digest>`; a bare tag is refused
by `ci/check-digests.sh`. To update a pin:

1. Resolve the new digest:
   `docker buildx imagetools inspect <registry/image:tag>` and read the
   multi-arch index `Digest`.
2. Update the reference — the two `ARG` pins at the top of the `Dockerfile`
   (build stage, distroless runtime), the entry in `ci/tool-images.env`
   (Semgrep, Kingfisher, Trivy — `aquasec/trivy` serves the `sca` and `iac`
   jobs), or every job `image:` line in `.gitlab-ci.yml` that reuses the Node
   build image — and commit the change for review.
3. Re-run the gates it feeds: `ci/check-digests.sh`, `pnpm lint`,
   `pnpm typecheck`, `pnpm test`, `pnpm build`, then rebuild the image and
   rerun the scanners without a baseline (`ci/secrets.sh`, `ci/sast.sh`):
   full history for secrets, whole tree for static analysis. For a Trivy
   bump, rerun both Trivy gates inside the new pinned image
   (`ci/sca.sh` with a prefetched `TRIVY_CACHE_DIR`, `ci/iac.sh`) — clean on
   this repository — and once on a deliberately vulnerable lockfile and a
   deliberately misconfigured Dockerfile, so the verdict path is proven
   against the new scanner version.

Local scanner binaries follow the same discipline through `mise.toml`: bump
the version (and checksum, where the backend supports one), run
`mise install`, and re-run the hooks. Semgrep rules are refreshed by bumping
`SEMGREP_RULES_SHA` in `ci/semgrep-rules.list` (or letting the floating pin
re-resolve after its 3-day cache window) and re-running `ci/sast.sh` without
a baseline (whole-tree scan).
