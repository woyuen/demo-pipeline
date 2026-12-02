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

| Command          | Behavior                                                |
| ---------------- | ------------------------------------------------------- |
| `pnpm lint`      | Biome check: format verification plus lint rules        |
| `pnpm typecheck` | TypeScript strict check; emits nothing                  |
| `pnpm test`      | Vitest run; hermetic (offline, in-process, no listener) |
| `pnpm test:py`   | pytest run over `test/gates/` (the gate logic)          |
| `pnpm build`     | Compiles the production artifact into `dist/`           |
| `pnpm start`     | Development watch server running the TypeScript sources |
| `pnpm serve`     | Runs the built artifact (`node dist/server.js`)         |

`pnpm format` writes formatting instead of only checking it.

## Git hooks (lefthook)

Commits and pushes are gated by lefthook. `lefthook.yml` composes the checks
and runs them **in parallel**, so the gate takes as long as its slowest check
and every check streams its own progress and result. Install the hooks once
per clone:

```sh
pnpm hooks:install
```

- `pre-commit` (every commit), in parallel: `pnpm lint`, `pnpm lint:py`
  (ruff over the gate logic), `pnpm typecheck`,
  the secret scan over the exact staged content
  (`python3 ci/gates/local.py secrets --staged`),
  the static analysis over the staged files
  (`python3 ci/gates/local.py sast {staged_files}`),
  and — when a `*gitlab-ci*.yml` file is staged — its GitLab CI schema check
  (`check-jsonschema --builtin-schema vendor.gitlab-ci`). The two scans run
  through the committed local gate entry, which chains the same preparation,
  tool, and verdict the pipeline jobs run.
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
- The gates are contract-driven: a Python preparation (stdlib only, on
  `PYTHON_IMAGE`) validates every input, computes every tool option, and
  writes a dotenv contract carrying the **complete tool argv** — every flag,
  threshold, target, and output path, with the policy defaults (blocking
  severities, skip directories) computed there and nowhere else; an input
  that cannot be encoded as a single argument (an ignore-file entry or scan
  target containing whitespace) fails the preparation. The tool executes
  through a one-line wrapper under `ci/` that holds **no validation of its
  own**: it word-splits the computed argv (with `set -f`, since argv values
  carry glob tokens), runs the tool, maps the exit code, and records
  evidence. Pipelines call the same wrappers byte-for-byte. GitLab:
  `image: $SEMGREP_IMAGE` and `script: ci/run-sast.sh`, with the baseline
  arriving as a declared adapter variable (`BASELINE_COMMIT:
  $CI_MERGE_REQUEST_DIFF_BASE_SHA` on the preparation job); GitHub: the
  same scan plus `github/codeql-action/upload-sarif` with
  `reports/semgrep.sarif`.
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
`kingfisher`, `check-jsonschema`) — run `mise install` after
cloning. The secret scanner makes no
outbound call (live validation disabled); the Semgrep rules are downloaded
once from the official semgrep-rules repository at the digest recorded in
`ci/semgrep-rules.list` and cached in `.semgrep-cache/` (shared with CI,
refreshed at most every 3 days). The rule set is built by the committed
Python gate module (`ci/gates/semgrep_rules.py`, behind the thin
`ci/semgrep-rules.sh` wrapper) on the pinned local tooling alone — the
mise interpreter and the virtualenv's pinned dependencies — never an ad-hoc
install. Container images are CI-only.

## CI pipeline (GitLab)

`.gitlab-ci.yml` is a thin provider adapter: every job body is a single call
to a `pnpm` script or a shared `ci/` wrapper, so local and CI run the same
commands. Every tool-executing gate is preceded by a **preparation** job
(`PYTHON_IMAGE`, stdlib-only Python) that validates the gate's inputs, fails
closed naming what is missing, and writes a **contract** — a dotenv artifact
of single-line `KEY=VALUE` data, never sourced, never secret, carrying the
complete computed tool arguments (and immutable image references) — that the
execution job consumes as injected variables. The execution wrapper holds no
validation of its own: it word-splits the computed argv, runs the tool, maps
the exit code, and records evidence. Blocking verdicts ride the tool's exit
code; evidence verdicts chain through the consuming preparation, and the
promotion preparation audits the complete evidence set before anything is
published. Four stages (grouping only — scheduling is the explicit `needs:`
edge every job declares; a job starts when every job it needs has succeeded,
and the image build chain starts at pipeline start so the image is staged
while the analysis gates still run):

| Stage     | Jobs                                                                                                                                          |
| --------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `check`   | `lint`, `secrets-prepare` → `secrets`, `check-digests`, `iac-prepare` → `iac`, `grype-db`                                                     |
| `build`   | `build`, `test`, `gate-logic`, `sast-prepare` → `sast`, `sca-prepare` → `sca`                                                                 |
| `package` | `docker-build-prepare` (`needs: []`) → `docker-build`                                                                                         |
| `secure`  | `supply-chain-*-prepare` → `supply-chain-*` (catalogue, matcher with the image verdict, signing), `docker-promote-prepare` → `docker-promote` |

The image flow is **stage → scan → evidence → promote** (design D1), with the
scan meaning the Grype matcher pass over the Syft catalogue of the staged
digest:

**Runner image caching.** The runners should keep pulled images on the node
instead of starting from a blank machine every job: in the GitLab Runner's
`config.toml`, set `pull_policy = ["if-not-present"]` (Kubernetes executors:
the equivalent `imagePullPolicy: IfNotPresent`). This is safe here precisely
because every image is digest-pinned — a `tag@sha256` reference is immutable,
so a cached copy can never be stale in a way that changes what runs (never do
this behind floating tags). The expensive non-image state is already cached
in-repo: the pnpm store and the Grype database (`grype-db` cache; the Trivy
configuration scan needs no database).

```
docker-build (buildah, starts at t=0)   supply-chain (alpine, three jobs)          docker-promote (buildah)
-------------------------------------   ------------------------------------------  ------------------------
build the image                         catalogue the SBOM (SPDX + CDX)             pull <registry>@sha256:D
push <registry>:staging                 match the catalogue with the image verdict  push <registry>:<commit SHA>
record digest D                         (grype --fail-on, the committed OpenVEX)    verify retained digest == D
                                        attest + sign the digest, verify
```

First full run on GitLab: the initial pipeline blocked at the container image
scan on the two `fix_deferred` libssl HIGHs of the distroless base (the gate
working as designed); with `vex/openvex.json` justifying them, the following
run published `<registry image path>:<commit SHA>` with promoted digest
`sha256:ad6899902d4360618e4cad6463e4ba7c88723a2fee4e2e52b3d6a3a71d5efdd5`,
re-read from the registry and compared against the scanned digest by
`ci/run-docker-promote.sh` before it exited 0.

**Measured wall-clock** (the dependency-driven scheduling above, the
single-scanner change of 2026-12-02): the pre-change pipeline ran **~8
minutes** end to end — its stage barriers serialized jobs with no data
dependency between them (the image build waited for every build-stage gate).
The first post-change pipeline, green from `check` to `docker-promote`, ran
in **6 min 05 s** — the critical path is now
`max(cheap gates, docker-build) → sbom → vex → sign → promote-audit →
promote`, with the image chain overlapping every analysis gate. The change
had targeted roughly half of the ~8 minutes; the measured saving is about a
quarter, and the honest remaining cost is the serial supply-chain chain
(three preparation → execution pairs) behind the image build — the
non-goals list of the change keeps those job pairs separate by design.

- The guarantee: the published `<commit SHA>` tag is created only by the
  promotion, which runs only when the scan passed, and it is verified to hold
  exactly the digest the scan consumed. The `staging` tag is the
  intra-pipeline handoff only; every step after the push addresses the image
  by digest, so a concurrent pipeline overwriting `staging` cannot change
  what is scanned or published.
- `docker-build-prepare` validates the registry variables and the
  `Dockerfile` (stdlib Python on `PYTHON_IMAGE`) and composes the staging
  reference into the build contract; `docker-build` runs
  `ci/run-docker-build.sh` in the pinned buildah image (no
  daemon, `STORAGE_DRIVER=vfs`, chroot isolation, storage scoped to the
  project directory): it builds the `Dockerfile`, pushes
  `<CI_REGISTRY_IMAGE>:staging` with the per-job ephemeral credentials (the
  password on standard input), and the record step writes the digest the
  registry retained (`buildah push --digestfile`) verbatim to
  `reports/image-digest.txt` and
  `reports/image.env` — published even when the job fails, the dotenv report
  injecting `IMAGE_DIGEST` into the jobs that depend on it. The recorded
  digest is not format-checked by the build itself: the consuming
  preparations (the supply-chain step and the promotion) reject anything that
  is not a sha256 identity, naming `IMAGE_DIGEST`. The build job fails
  closed when the build, the login or the push fails.
- `supply-chain-vex-prepare` validates the catalogue the sbom job produced
  (it must name the recorded digest), the prefetched Grype database, the
  committed `vex/openvex.json` and the shared blocking severities, and
  composes the matcher argv with the image blocking verdict embedded;
  `supply-chain-vex` runs `ci/run-vex.sh` on the pinned Alpine base (Grype
  installed at job start from its checksum-verified release): one invocation
  over `sbom:reports/sbom.syft.json` with the prefetched database (updates
  disabled — a gate never downloads a database), the committed OpenVEX and
  `--fail-on` from the shared threshold. The matcher pass carries **the
  image blocking verdict**: a CRITICAL/HIGH finding no committed statement
  justifies exits non-zero (measured: grype's `--fail-on` exits 2, the
  wrapper normalizes it to 1), reporting MEDIUM/LOW, and treating a scan
  that could not run as an error that blocks in every mode. It publishes
  `reports/grype.json`, `reports/grype.cdx.json` and `reports/grype.sarif`,
  plus `reports/vex.openvex.json` — the committed document itself, byte for
  byte (Grype applies OpenVEX but has no OpenVEX output format; no
  conversion happens). A VEX statement (`status: not_affected`) must name
  the affected **package PURL** (an image-level product id does not match)
  and carries its justification in `detail`; the statements cover the
  `fix_deferred` OpenSSL issues of the distroless base, the glibc gettext
  issue and the libstdc++ issues of the GCC runtime — each grounded in what
  the shipped runtime never executes (no QUIC, no TLS termination, no CMS,
  no DANE, no gettext, no C++ application code). Re-review them on every
  base-image bump and whenever the fresh database reports a new HIGH on the
  base.
- `docker-promote-prepare` audits the complete evidence set — every expected
  report exists and is non-empty — and the digest equality between what the
  build recorded and what the scan consumed, carrying the staged digest as
  its own contract value; `docker-promote` runs
  `ci/run-docker-promote.sh` in the pinned buildah image:
  it pulls the staged image **by digest**, pushes
  `<CI_REGISTRY_IMAGE>:<CI_COMMIT_SHA>`, re-reads the digest the registry
  retains for that tag, and fails closed naming both digests when it differs
  from the staged digest. `needs: [docker-promote-prepare]` makes it run
  only after the audited evidence passed. It publishes
  `reports/pushed-image-digest.txt` and `reports/pushed-image.env` (even on
  failure, as failure evidence).
- The secret and analysis jobs are diff-aware: on a merge-request pipeline
  the adapter declares `BASELINE_COMMIT: $CI_MERGE_REQUEST_DIFF_BASE_SHA` on
  the preparation jobs; a pipeline without a diff base scans everything
  (full history for secrets, whole tree for analysis), and an all-zero
  value is treated as no baseline. Locally the hooks resolve the same
  variable through `ci/baseline-commit.sh`:
  `BASELINE_COMMIT="$(ci/baseline-commit.sh)" python3 ci/gates/local.py secrets` /
  `python3 ci/gates/local.py sast`.
- `sca-prepare` / `iac-prepare` validate their inputs and the shared
  blocking severities (the SCA preparation also checks the prefetched Grype
  database) and compute the complete tool argv; `sca` runs `ci/run-sca.sh`:
  a Grype scan of the repository source — the dependency graph declared by
  the committed lockfile and manifest (`pnpm-lock.yaml`,
  `requirements.txt`, with `package.json` added through
  `SYFT_SELECT_CATALOGERS`) — one invocation carrying both the blocking
  verdict (`--fail-on`, measured exit 2 on a finding at or above the
  threshold) and the evidence (`-o json=reports/grype-sca.json`,
  `-o sarif=reports/grype-sca.sarif`). `iac` runs `ci/run-iac.sh`: a Trivy
  configuration scan (`trivy config`) over the build and deployment
  configuration shipped with the build — the container build definition, the
  pipeline definitions and the SQL migration files are inside the scan scope;
  the pinned Trivy rule set detects Dockerfile, Kubernetes, Terraform,
  CloudFormation, Helm and Ansible formats (the migration SQL produces no
  findings under it). Documentation (`*.md`), tooling caches and generated
  outputs are outside the scan scope. Both block on
  CRITICAL/HIGH findings (the blocking severities live in the computed
  argv, one shared threshold — `SCAN_BLOCKING_SEVERITY` — computed by the
  preparations): the SCA findings when no committed VEX statement justifies
  them, the configuration findings when no `.trivyignore` entry covers
  them. Both report MEDIUM/LOW without blocking and treat a scan that could
  not run as an error that blocks in every mode; each writes a
  full-severity JSON (`reports/grype-sca.json`, `reports/trivy-iac.json`)
  plus the published SARIF.
- `grype-db` prefetches the Grype vulnerability database into `.grypedb/`
  (`ci/grype-db.sh`: a stamp beside the database marks the last download;
  older or missing — beyond the 18-hour window — means download), shared
  with the `sca` and `supply-chain-vex` jobs through the `grype-db` cache
  (pulled only, never pushed by a gate). Both Grype gates run against that
  prefetched database with updates disabled and fail closed when the cache
  holds none — a gate never downloads a database itself, and the prefetch
  job applies no severity threshold of its own: it only makes the database
  available. The Trivy configuration scan needs no database.
- The configuration scan reads its exclusion list from the committed
  `.trivyignore` at the repository root and passes it explicitly to every
  scan (`--ignorefile`): one entry per line (a misconfiguration check id),
  `#` comments and blank lines allowed, every entry with its justification
  beside it. An empty file is valid (nothing ignored); a missing file fails
  the gate instead of scanning unfiltered, and the gate carries no ignore
  entry of its own. The Grype gates carry no exclusion list of their own:
  vulnerability exclusions are the committed VEX statements the scanner
  applies.
- `reports/kingfisher.sarif`, `reports/semgrep.sarif`, `reports/grype-sca.sarif`,
  `reports/trivy-iac.sarif`,
  `reports/image-digest.txt`, `reports/image.env`,
  `reports/pushed-image-digest.txt`, `reports/pushed-image.env`, the
  supply-chain evidence (`reports/sbom.spdx.json`, `reports/sbom.cdx.json`,
  `reports/grype.json`, `reports/vex.openvex.json`, `reports/cosign.pub`,
  `reports/cosign-*.bundle.json`) are published as artifacts (the digest
  pairs and the supply-chain evidence even when their job fails), so a
  failing gate keeps its evidence and later stages share it.
- `check-digests` runs the stdlib-only Python guard directly
  (`PYTHONPATH=ci python3 -m gates.check_digests`, on `PYTHON_IMAGE`) over
  the pinned image file and the
  Dockerfile base images: a bare tag fails the pipeline.
- The pipeline's own `image:` lines must be `tag@sha256` or a `$VAR`; a
  repository-owned Semgrep rule (`ci/semgrep/pipeline-images.yml`, added as a
  second config to the SAST gate) fails the scan on a bare or floating tag.
- The supply-chain evidence (`ci/run-sbom.sh`, `ci/run-vex.sh` and
  `ci/run-sign.sh` in three sequential jobs —
  `supply-chain-sbom`, `supply-chain-vex`, `supply-chain-sign`, chained with
  `needs:`, hermetically tested under `pnpm test:py`):
  - The SBOM is produced by Syft from a single catalogue pass over the image
    digest, in both CRA-recognised formats: SPDX (`reports/sbom.spdx.json`)
    and CycloneDX (`reports/sbom.cdx.json`), plus the native catalogue
    document (`reports/sbom.syft.json`) the matcher consumes — so the two
    published formats cannot drift apart and the matcher never contacts the
    registry.
  - The VEX is **OpenVEX only** (`reports/vex.openvex.json`): the committed
    statements in force for this build, published verbatim and verified
    identical to the committed input — the one format the consumer actually
    reads (the Grype matcher applies OpenVEX as its `--vex` input, for both
    the image verdict and the source SCA). No CycloneDX VEX is produced and no
    conversion step runs: the upstream tools measured on this pipeline have
    no OpenVEX output format (Grype 0.122.1 refuses `-o openvex` and carries
    no trace of the applied VEX in its JSON — its CycloneDX and SARIF
    reports carry the findings with no `analysis` states), so a derived
    second document would be a hand-written transformation of the same
    statements — rejected. The matcher publishes its own CycloneDX and SARIF
    reports of the scan (`reports/grype.cdx.json`, `reports/grype.sarif`)
    beside the scan record; they are vulnerability reports, not VEX
    documents. The SBOM is the document published in both CRA-recognised
    formats. Grype requires the statements to carry `timestamp` fields.
  - Cosign signs the image digest and attaches each document as a signed
    in-toto attestation using a **per-job ephemeral key pair**: the private
    key never leaves the job; only the public key (`reports/cosign.pub`) and
    the attestation bundles (`reports/cosign-*.bundle.json`) are published as
    artifacts, and verification is offline with that public key. The honest
    limitation to accept: the signature is verifiable only by whoever holds
    the published public key of that pipeline — no third-party or
    transparency-log verifiability. Cosign keyless signing (Fulcio/Rekor) was
    rejected: it needs project-level OIDC configuration and outbound access
    to a transparency log, dependencies this demo's gate deliberately avoids.
  - The gate is three ordered, fail-closed job pairs — preparation
    (`PYTHON_IMAGE`, stdlib Python) → execution (pinned alpine, tool
    installed at job start from its checksum-verified release) — chained
    with `needs:`:
    `prepare_sbom` validates the digest contract and the registry variables →
    Syft catalogues the staged digest (both SBOM formats + the native
    catalogue);
    `prepare_vex` validates the catalogue it consumes (it must name the
    recorded digest), the committed VEX, the prefetched database and the
    shared blocking severities → Grype matches over
    the catalogue with the committed statements applied, carrying the image
    blocking verdict (`--fail-on` from the shared threshold; scan record +
    CycloneDX + SARIF, prefetched database, updates disabled, no registry
    contact) → the committed OpenVEX is published verbatim;
    `prepare_sign` validates every document
    (identity
    markers, the digest in both SBOMs, the catalogue and the scan record,
    equal SBOM component sets at the purl-property level, the published VEX
    identical to the committed input and carrying statements) and applies
    no severity policy of its own — the verdict is the matcher pass's own
    `--fail-on` exit code (design D3) → the slim driver generates the ephemeral
    key pair → three attestations → signs the digest → verifies offline. Any
    missing input, document, attestation,
    signature or verification fails its job and everything later is never
    started, so nothing later is claimed as evidence; whatever was already
    written stays published (`when: always`).
  - Published artifacts, each linked to the scanned digest
    (`<registry image path>@sha256:$IMAGE_DIGEST`, never a tag):
    `reports/sbom.spdx.json` and `reports/sbom.cdx.json` (the SBOM in both
    CRA-recognised formats, one component set), `reports/sbom.syft.json`
    (the catalogue the matcher consumes), `reports/grype.json` (the
    scan record proving the matcher ran with the
    committed statements applied), `reports/grype.cdx.json` and
    `reports/grype.sarif` (the matcher's CycloneDX and SARIF reports of the
    same scan), `reports/vex.openvex.json` (the
    VEX), `reports/cosign.pub` (the public key verifying everything), and
    `reports/cosign-sbom-spdx.bundle.json`, `reports/cosign-sbom-cdx.bundle.json`
    and `reports/cosign-vex.bundle.json` (one attestation bundle per
    document, each naming its predicate type and the digest). The signature
    and the attestations themselves are attached to the digest in the
    registry; the bundles are the offline-verifiable evidence.
- The supply-chain
  jobs run on the pinned Alpine base (`ALPINE_IMAGE`) and install their tool
  at job start from a checksum-verified GitHub release: the Syft, Grype and
  Cosign versions live in `ci/tool-versions.list` (`SYFT_VERSION`,
  `GRYPE_VERSION`, `COSIGN_VERSION`) and are installed by
  `ci/install-syft.sh`, `ci/install-grype.sh` and `ci/install-cosign.sh` —
  alongside Trivy (the pinned `TRIVY_IMAGE` serving the `iac` job) and buildah
  (the `docker-build` and `docker-promote` jobs).
- `vexctl` (OpenVEX CLI, mise-pinned `aqua:openvex/vexctl` with release
  checksum verification) authors the statements of `vex/openvex.json` by
  hand. Each statement must carry a `timestamp` — the Grype matcher refuses
  timeless statements (`unable to cascade timestamp from doc to timeless
  statement`). To justify a new finding, add a statement naming the affected
  package PURL
  exactly as the matcher reports it (`reports/grype.json`), then re-run the
  matcher locally (the trial commands below)
  to confirm it accepts the statement before pushing:

  ```sh
  mise exec -- vexctl add -i vex/openvex.json \
    "pkg:deb/debian/<package>@<version>?arch=amd64&distro=debian-13.8" \
    CVE-XXXX-XXXX not_affected \
    --justification vulnerable_code_not_in_execute_path \
    --impact-statement "<why this product is not affected, with the evidence>"
  mise exec -- vexctl list status       # valid statuses
  mise exec -- vexctl list justification # valid justifications
  ```
- The adapter is schema-checked in `pre-commit` (staged `*gitlab-ci*.yml`), so
  a malformed pipeline is caught before it reaches the provider.
- Node jobs (`lint`, `build`, `test`) extend a hidden `.node` template that
  installs the pinned pnpm and runs a frozen `pnpm ci` against the committed
  lockfile, caching the store across pipelines. The scanner and shell-only
  guard jobs (`secrets`, `sast`, `iac`, `sca`, `grype-db`,
  `check-digests`, `docker-build`, `supply-chain-sbom`,
  `supply-chain-vex`, `supply-chain-sign`, `docker-promote`) do not extend
  it, so they never install Node dependencies.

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

### Python gate development

The gate logic under `ci/gates/` is Python, tested with pytest and linted with
ruff (all exact-pinned in `requirements.txt`, alongside the PyYAML the Semgrep
rule-set filter parses with). The local interpreter is
mise-pinned to the same 3.13 minor the CI gate jobs run in `PYTHON_IMAGE`
(`ci/tool-images.env`), and the dev tooling lives in a gitignored project
virtualenv. Bootstrap it once:

```sh
mise install python
mise exec -- python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Then run the gate tests and the Python lint through the pinned command
surface (`pnpm test:py`, and `pnpm lint` for Biome plus ruff). `mise exec --
python --version` prints the pinned minor. Re-running the `pip install` step
applies a refreshed `requirements.txt` pin to an existing virtualenv.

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

### Image digest identity

buildah normalizes the image manifest on every copy, measured on the pinned
`buildah/stable:v1.41.5` image: the storage-record digest
(`buildah inspect --format '{{.FromImageDigest}}'`), the digest of an exported
Docker archive, and the digest the registry retains are three different
values. The authoritative identity is therefore what the registry retains,
which `buildah push --digestfile` reports — verified against a live registry's
`Docker-Content-Digest` during the trial:

| measured hop                                    | digest              |
| ----------------------------------------------- | ------------------- |
| storage record of the built image               | `bf6ec2a7…`         |
| manifest in an exported `docker-archive`        | `45d9ded2…`         |
| manifest in an exported `oci-archive`           | `83ee873d…`         |
| registry `Docker-Content-Digest` after the push | `83ee873d…`         |
| `buildah push --digestfile` content             | `83ee873d…` (equal) |

The pipeline flow is **stage → scan → evidence → promote**: the build job pushes the image
to `<registry image path>:staging`, records the registry-retained digest in
`reports/image-digest.txt` and `reports/image.env`, the scan job scans
`<registry image path>@sha256:<digest>` from the registry, the three
supply-chain jobs produce the signed SBOM and VEX evidence for that same
digest, and the promotion
job — only after the scan and the supply-chain evidence passed — pulls the
staged image **by digest** and publishes it under
`<registry image path>:<commit SHA>`, re-reading the retained digest and
failing closed on any mismatch. Every step after the staging push addresses
the image by digest, so the floating `staging` tag is only the intra-pipeline
handoff.

Local verification commands (executed during the trial; in CI the registry
credentials are the per-job ephemeral `CI_REGISTRY_USER` /
`CI_REGISTRY_PASSWORD` GitLab provides, and `ci/run-docker-build.sh` reads them
from the environment):

```sh
# a throwaway TLS registry (digest-pinned image, self-signed CA)
docker run -d --name trial-registry -p 127.0.0.1:5000:5000 \
  -e REGISTRY_HTTP_ADDR=0.0.0.0:5000 \
  -e REGISTRY_HTTP_TLS_CERTIFICATE=/certs/registry.crt \
  -e REGISTRY_HTTP_TLS_KEY=/certs/registry.key \
  -v "$PWD/reports/format-trial/tls:/certs:ro" \
  registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373

# the real build script inside the pinned buildah image; SSL_CERT_FILE trusts
# the trial CA without touching the image, and the storage stays in reports/
docker run --rm --network host --cap-add SYS_ADMIN --cap-add SYS_RESOURCE \
  --security-opt apparmor=unconfined \
  -e CONTAINERS_STORAGE_CONF=/work/reports/format-trial/storage-build.conf \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/registry.crt \
  -e BUILDAH_ISOLATION=chroot \
  -e CI_REGISTRY=localhost:5000 \
  -e CI_REGISTRY_IMAGE=localhost:5000/trial/build \
  -e CI_REGISTRY_USER=ci-user \
  -e CI_REGISTRY_PASSWORD="<per-job ephemeral password>" \
  -v "$PWD:/work" -w /work \
  "$(grep '^BUILDAH_IMAGE=' ci/tool-images.env | cut -d= -f2-)" \
  sh ./ci/run-docker-build.sh

# the ground truth: the digest the registry retained for the staged image
curl -sI --cacert reports/format-trial/tls/registry.crt \
  "https://localhost:5000/v2/trial/build/manifests/staging" \
  -H "Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
```

### Image matcher verification (real scanner)

Executed against the pinned Syft 1.57.2 and Grype 0.122.1 (installed by
`ci/install-syft.sh` / `ci/install-grype.sh`) and the pinned distroless base
the Dockerfile builds on. The matcher consumes a Syft catalogue of the image
by digest — never a registry contact — and carries the image blocking
verdict (`--fail-on` from the shared threshold) with the committed
`vex/openvex.json` applied; a statement must name the affected **package
PURL** — image-level product identifiers do not match:

```sh
# the catalogue and the matcher trial (reports/ is gitignored)
mkdir -p reports/matcher-trial
INSTALL_DIR="$PWD/reports/grype-trial" ci/install-syft.sh
INSTALL_DIR="$PWD/reports/grype-trial" ci/install-grype.sh
GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" PATH="$PWD/reports/grype-trial:$PATH" \
  ci/grype-db.sh
PATH="$PWD/reports/grype-trial:$PATH" syft -q \
  docker:gcr.io/distroless/nodejs26-debian13@sha256:a84242e747fbb5aaaa0180c273b6f7130ca34b3300082192ef58eea96089eb3c \
  -o syft-json=reports/matcher-trial/sbom.syft.json
GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" PATH="$PWD/reports/grype-trial:$PATH" \
  grype -q \
  sbom:reports/matcher-trial/sbom.syft.json \
  --fail-on high --vex vex/openvex.json \
  -o json=reports/matcher-trial/grype.json \
  -o cyclonedx-json=reports/matcher-trial/grype.cdx.json \
  -o sarif=reports/matcher-trial/grype.sarif
```

Measured (2026-12-02, fresh database): the pass exits 0 with every HIGH
finding on the base (the `fix_deferred` OpenSSL issues of `libssl3t64`, the
glibc gettext issue, and the libstdc++ issues of the GCC runtime) suppressed
by the committed statements — each recorded in the report's
`ignoredMatches` beside the statements that justify it. Removing a
statement brings its finding back into the blocking set and the pass exits
2: the verdict is live, not decoration. A deliberately vulnerable base
(e.g. `debian:11`, catalogued the same way) blocks: exit 2, its HIGH/CRITICAL
findings live in the report, and no promotion job runs.

### SCA gate verification (real scanner)

The SCA gate is one Grype invocation over the repository source (measured on
the pinned Grype 0.122.1 with a locally prefetched database; the measured
facts are recorded in the `ci/run-sca.sh` header): the complete reports are
written before the blocking exit (`--fail-on` exits 2 on a finding at or
above the threshold), a finding a committed `not_affected` statement justifies
stays outside the blocking set (it moves to `ignoredMatches`), and the source
scan catalogues `pnpm-lock.yaml`, `package.json` and `requirements.txt` (the
preparation adds `package.json` through `SYFT_SELECT_CATALOGERS` — the default
directory cataloger is lockfile-only on syft 1.57.2). The trial:

```sh
# the pinned Grype (checksum-verified install) and the prefetched database
INSTALL_DIR="$PWD/reports/grype-trial" ci/install-grype.sh
GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" PATH="$PWD/reports/grype-trial:$PATH" \
  ci/grype-db.sh

# the real gate against this checkout: preparation + wrapper through the
# local entry — exits 0 with reports/grype-sca.json and reports/grype-sca.sarif
# written (this repository is clean)
PATH="$PWD/reports/grype-trial:$PATH" GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" \
  VEX_FILE=vex/openvex.json python3 ci/gates/local.py sca
```

A deliberately vulnerable dependency sample (a `requirements.txt` pinning e.g.
`pyyaml==5.1`, catalogued and matched offline against the prefetched database)
blocks: exit non-zero, the finding named in `reports/grype-sca.sarif`, and
both reports still written. The same sample with a committed `not_affected`
OpenVEX statement naming its purl passes: exit 0, the finding recorded in the
report's `ignoredMatches`.

### Refreshing a pinned image digest

Every base image is referenced as `tag@sha256:<digest>`; a bare tag is refused
by the digest guard (`PYTHONPATH=ci python3 -m gates.check_digests`, the
`check-digests` job). To update a pin:

1. Resolve the new digest:
   `docker buildx imagetools inspect <registry/image:tag>` and read the
   multi-arch index `Digest` (for quay.io images the registry's manifest
   endpoint `GET /v2/<name>/manifests/<tag>` with the index Accept header
   works too; verify by hashing the returned index body). For `PYTHON_IMAGE`
   the same procedure applies: `docker buildx imagetools inspect
   python:3.13-slim`, then pin the resolved digest — and keep the local
   interpreter on the same 3.13 minor (`mise.toml`).
2. Update the reference — the two `ARG` pins at the top of the `Dockerfile`
   (build stage, distroless runtime), the entry in `ci/tool-images.env`
   (Trivy — `aquasec/trivy` serves the `iac` job; buildah serves the
   `docker-build` and `docker-promote` jobs; Alpine serves the `grype-db`,
   `sca` and supply-chain jobs; `python:3.13-slim` is `PYTHON_IMAGE`, the
   host of every gate preparation and the gate-logic tests), or every job
   `image:` line in `.gitlab-ci.yml`
   that reuses the Node build image — and commit the change for review.
   A supply-chain tool version bump is the same kind of reviewable change:
   bump the version in `ci/tool-versions.list` (`SYFT_VERSION`,
   `GRYPE_VERSION` or `COSIGN_VERSION`); the installers
   (`ci/install-*.sh`) verify the downloaded artifact against the release's
   published checksums file at job start.
3. Re-run the gates it feeds: `PYTHONPATH=ci python3 -m gates.check_digests`,
   `pnpm lint`,
   `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm test:py`,
   `pnpm build`, then rebuild the image and
   rerun the scanners without a baseline
   (`python3 ci/gates/local.py secrets`, `python3 ci/gates/local.py sast`):
   full history for secrets, whole tree for static analysis. For a Grype
   version bump, re-run **both vulnerability gates** — the SCA source scan
   (`ci/run-sca.sh` with a prefetched `GRYPE_DB_CACHE_DIR`, trial commands
   above) and the matcher pass against a catalogued image — clean on this
   repository, and once on a deliberately vulnerable lockfile and a
   deliberately vulnerable base image, so the verdict path is proven
   against the new scanner version; a fresh database also re-reports the
   base, so re-check `vex/openvex.json` (see below). For a `TRIVY_IMAGE`
   digest bump, rerun the IaC gate inside the new pinned image
   (`ci/run-iac.sh`) — clean on this repository — and once on a
   deliberately misconfigured Dockerfile. For a buildah bump, re-run the
   build, the matcher and the promotion against the trial registry (the
   commands above): the recorded digest must equal the registry's
   `Docker-Content-Digest` at both the staging push and the promotion, and
   the promotion must refuse a mismatched digest. For a supply-chain tool
   version bump (`ci/tool-versions.list`), re-run the supply-chain evidence
   gate against a staged image: the install scripts verify the new release
   checksums, the SBOM (both formats), the OpenVEX, the attestations, the
   signature and the offline verification must all succeed, and a
   deliberately bad sample (a dropped VEX statement, a tampered digest, a
   mismatched checksum) must still fail the gate. After any base-image
   bump — and whenever a fresh database reports a new HIGH on the base —
   re-review `vex/openvex.json`: the
   statements name the affected package PURLs of the shipped base version and
   must be re-justified (or dropped, letting the gate speak) against the new
   package inventory.

Local scanner binaries follow the same discipline through `mise.toml`: bump
the version (and checksum, where the backend supports one), run
`mise install`, and re-run the hooks. Semgrep rules are refreshed by bumping
`SEMGREP_RULES_SHA` in `ci/semgrep-rules.list` (or letting the floating pin
re-resolve after its 3-day cache window) and re-running
`python3 ci/gates/local.py sast` without
a baseline (whole-tree scan). `vexctl` (OpenVEX authoring for
`vex/openvex.json`) is mise-pinned through the aqua backend, which verifies
the GitHub release checksums; the supply-chain job applies and attests these
statements in CI.
