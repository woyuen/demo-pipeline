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
  and — when a `*gitlab-ci*.yml` or a `.github/workflows/*.yml` file is
  staged — its adapter schema check (the same pinned `check-jsonschema`:
  `vendor.gitlab-ci` for GitLab, the vendored `vendor.github-workflows`
  builtin for GitHub). The two scans run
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
  same scan, whose `reports/semgrep.sarif` travels as the named artifact
  `semgrep-sarif`.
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
`ci/semgrep-rules.list` and cached in `.semgrep-cache/` (shared with CI;
the cache entry is keyed on the committed rules configuration). The rule
set is built by the committed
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

| Stage     | Jobs                                                                                                                                                                                                                     |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `check`   | `lint`, `secrets-prepare` → `secrets`, `check-digests`, `iac-prepare` → `iac`, `grype-db`                                                                                                                                |
| `build`   | `build`, `test`, `gate-logic`, `sast-prepare` → `sast`, `sca-prepare` → `sca`                                                                                                                                            |
| `package` | `docker-build` (merged trivial pair, `needs: []`)                                                                                                                                                                        |
| `secure`  | `cbom-repo` (`needs: []`), `cbom-image`, `cbom-merge-prepare` → `cbom-merge`, `supply-chain-vex-prepare` → `supply-chain-vex`, `supply-chain-sign-prepare` → `supply-chain-sign`, `docker-promote` (merged trivial pair) |

The image flow is **stage → scan → evidence → promote** (design D1), with the
scan meaning the Grype matcher pass over the Syft catalogue of the staged
digest:

### Outdated pipelines are canceled

A new pipeline on the same branch cancels the outdated ones: the root
workflow declares `workflow:auto_cancel` with `on_job_failure: all` (a
failing gate stops the whole pipeline and its running jobs) and
`on_new_commit: interruptible` (a new commit's pipeline cancels every
interruptible job of an older pipeline on that branch as soon as it starts —
every job inherits `default: interruptible: true`, so the whole outdated
pipeline is canceled, never wasting runners on stale work). Both behaviors
require the project setting **Auto-cancel redundant pipelines** (Settings →
CI/CD → General pipelines) — an operator action like the `pull_policy`
below; without it only the pending older pipelines are canceled.

### Artifacts: transient contracts expire, evidence is kept

Every artifact the pipeline stores falls into one class (prune-transient-
artifacts change, design D1), and the classification lives in one committed
file, `ci/transient-artifacts.list` (one line per identity:
`<github-upload-name> <gitlab-job> <class>`), which the wiring suites
(`pnpm test:py`) enforce entry for entry on both providers — an artifact
declaration that is classified nowhere fails the suite:

- **Transient** — exists only to cross a job boundary: the four gate
  contract dotenvs (`secrets-prepare`, `iac-prepare`, `sast-prepare`,
  `sca-prepare`), the two transport bundles (`cbom-merge-prepare`,
  `supply-chain-sign-prepare`), and the VEX preparation's contract. These
  seven GitLab artifact blocks declare `expire_in: 1 hour`.
- **Evidence** — the run's proof: gate reports, the SBOM/CBOM/VEX
  documents, attestation bundles, the public key, the digest records. No
  artifact block publishing evidence declares any expiration; the
  platform default retention applies.

The one-hour window is uniform across the transient class and sits ~4x
above the measurement it must outlive: the last consumer of the early
transients is the promotion at pipeline end, and the measured green run of
2026-12-09 took ~10–15 minutes wall clock plus queue variance. Revisit the
window if a pipeline **consistently exceeds ~45 minutes** — until then any
shorter value saves an unmeasurable share of daily storage. An expired
transient artifact changes no verdict: expiration is a storage measure,
never a gate, and a failed pipeline's contracts are recomputable locally
through the committed gate entry (`ci/gates/local.py`), which fails closed
with the same messages.

**Operator action** (the same pattern as Auto-cancel): enable the project
setting **Keep artifacts from the most recent successful pipelines**
(Settings → CI/CD → General pipelines). History then prunes itself — the
retention settings above apply — while the last green pipeline's evidence
stays browsable.

**Runner image caching.** The runners should keep pulled images on the node
instead of starting from a blank machine every job: in the GitLab Runner's
`config.toml`, set `pull_policy = ["if-not-present"]` (Kubernetes executors:
the equivalent `imagePullPolicy: IfNotPresent`). This is safe here precisely
because every image is digest-pinned — a `tag@sha256` reference is immutable,
so a cached copy can never be stale in a way that changes what runs (never do
this behind floating tags). The expensive non-image state is already cached
in-repo: the pnpm store, the release tarballs the installers fetch
(version-keyed, checksum-verified at every run), and the Grype database
(`grype-db` cache; the Trivy configuration scan needs no database).

```
docker-build (buildah, starts at t=0)   cbom-repo (starts at t=0)                  docker-promote (regctl)
-------------------------------------   -----------------------------------------  ------------------------
build the image (cached layers          catalogue the source CBOM (cdxgen cbom)     copy <registry>@sha256:D
  when the inputs are unchanged)                                                   → <registry>:<commit SHA>
push <registry>:staging                 supply-chain (alpine, three passes)         verify retained digest == D
record digest D                         catalogue the SBOM (SPDX + CDX) over the
                                        staged digest, match the catalogue with
                                        the image verdict (grype --fail-on, the
                                        committed OpenVEX), scan the image CBOM
                                        (CBOMkit-theia over the staged digest),
                                        merge + validate both CBOMs
                                        (cyclonedx-cli --fail-on-errors), attest
                                        the four documents + sign the digest,
                                        verify offline
```

### The image build's storage

The image build is **cold and ephemeral by measurement** (design D1,
revised user decision): the build of this `Dockerfile` took 75 s locally
and ~2–3 minutes in CI — under the 3-minute line the build-cache decision
table draws — while the persisted buildah storage cost more to fill,
restore and save (upload) than the warm run saved, so no project cache is
declared on the `docker-build` job and no storage conf is written. The
measured facts that motivated the (reverted) experiment — layer reuse
requires `--layers` on the pinned buildah, changed inputs re-execute only
the changed steps, the login authfile stays outside a scoped graphroot,
and a relative storage-conf path breaks buildah's build subprocesses —
stay recorded in the `ci/run-docker-build.sh` header, so a future change
can re-open the question with the same instruments.

The known faster driver is documented, not wired: `fuse-overlayfs` ships
in the pinned `BUILDAH_IMAGE` and often halves build time, but it requires
a privileged runner (`/dev/fuse` and user namespaces are refused in this
unprivileged job — measured). Switching `STORAGE_DRIVER` alone would break
the build until the runner operator changes the `config.toml`; treat it as
an operator-verified alternative.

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
`max(cheap gates, docker-build) → sbom → vex → sign → promote`, with the
image chain overlapping every analysis gate. The duration-optimization
change measured both regimes on the first GitLab runs (2026-12-02): the
**cold run — caches empty, cache-fill cost included — 8 min 53 s**, and the
**warm run — 4 min 56 s**, a minute under the single-scanner baseline. The
measured mechanisms behind the warm run: three job starts removed from the
critical path (the merged trivial pairs — build, catalogue, promotion), the
promotion as a single registry-to-registry copy instead of a
buildah pull + push (skopeo's at the time of the measurement; the
release-pinned regctl binary performs it since the regctl change), and the
whole image chain overlapping the analysis
gates. The build itself is cold by measurement (no layer cache — see the
build-storage note). Two warm runs are recorded: **4 min 56 s** with the
`TARBALL_CACHE_DIR` fix just landed (the installer tarball cache was
declared but not yet named to the helper — the
`.tarball-cache/: no matching files` warning was the symptom) and
**5 min 06 s** with the tarball cache active (checksums fetched fresh, the
tarballs served from the cache): the tarball saving — release downloads of
a few MB against the registry and runner transfers that dominate — is
within the run-to-run variance of the same pipeline.

- The guarantee: the published `<commit SHA>` tag is created only by the
  promotion, which runs only when the scan passed, and it is verified to hold
  exactly the digest the scan consumed. The `staging` tag is the
  intra-pipeline handoff only; every step after the push addresses the image
  by digest, so a concurrent pipeline overwriting `staging` cannot change
  what is scanned or published.
- The image build is a **merged trivial pair** (design D5): no preparation
  job. `docker-build` runs `ci/run-docker-build.sh` in the pinned buildah
  image
  (no daemon, `STORAGE_DRIVER=vfs`, chroot isolation — no extra runner
  capabilities; the build is cold and ephemeral, no project cache). The
  wrapper guards its trivial
  inputs fail-closed before any tool runs (each registry variable named when
  missing, the Dockerfile present): it builds the `Dockerfile`, pushes
  `<CI_REGISTRY_IMAGE>:staging` with the per-job ephemeral credentials (the
  password on standard input), and the record step writes the digest the
  registry retained (`buildah push --digestfile`) verbatim to
  `reports/image-digest.txt` and
  `reports/image.env` — published even when the job fails, the dotenv report
  injecting `IMAGE_DIGEST` into the jobs that depend on it. The recorded
  digest is not format-checked by the build itself: the consuming wrappers
  (the catalogue and the promotion) reject anything that
  is not a sha256 identity, naming `IMAGE_DIGEST`. The build job fails
  closed when the build, the login or the push fails, and never because a
  cache entry was unusable: that degrades to a cold build.
- The SBOM catalogue is also a **merged trivial pair** (design D5): no
  preparation job. `supply-chain-sbom` runs `ci/run-sbom.sh` after
  installing Syft, and the wrapper guards the digest contract fail-closed
  (`IMAGE_DIGEST` a sha256 identity, the registry variables present) and
  composes the catalogue argv itself. The catalogue the job produces is
  validated by the VEX preparation (it must name the recorded digest).
- `supply-chain-vex-prepare` validates the catalogue the sbom job produced
  (it must name the recorded digest), the grype-db prefetch's published
  contract (`reports/grype-db-ok.env` — the verified-database attestation),
  the committed `vex/openvex.json` and the shared blocking severities, and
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
- The promotion is also a **merged trivial pair** (design D5): no separate
  audit job. `docker-promote` runs `ci/run-docker-promote.sh` in the pinned
  Alpine base (regctl, the release-pinned binary, installed at job start by
  `ci/install-regctl.sh`) and audits the complete evidence set in-job, before the copy
  — every expected report exists and is non-empty (the evidence jobs'
  artifacts are downloaded into the job) and the digest the build recorded
  equals the digest the scan consumed; a failed audit exits non-zero before
  the registry is contacted. Then it performs
  one registry-to-registry `regctl image copy` of the staged image **by digest**
  to `<CI_REGISTRY_IMAGE>:<CI_COMMIT_SHA>` (no pull-into-storage hop), then
  it re-reads the digest the registry retains for that tag (`regctl manifest
  get`) and fails closed
  naming both digests when it differs
  from the staged digest. `needs:` makes it run
  only after the evidence jobs passed. It publishes
  `reports/pushed-image-digest.txt` and `reports/pushed-image.env` (even on
  failure, as failure evidence). The credentials reach regctl through the
  job environment only (the password on standard input into a job-local
  regctl configuration under the job's temp directory, removed with it).
- The secret and analysis jobs are diff-aware: on a merge-request pipeline
  the adapter declares `BASELINE_COMMIT: $CI_MERGE_REQUEST_DIFF_BASE_SHA` on
  the preparation jobs; a pipeline without a diff base scans everything
  (full history for secrets, whole tree for analysis), and an all-zero
  value is treated as no baseline. Locally the hooks resolve the same
  variable through `ci/baseline-commit.sh`:
  `BASELINE_COMMIT="$(ci/baseline-commit.sh)" python3 ci/gates/local.py secrets` /
  `python3 ci/gates/local.py sast`.
- `sca-prepare` / `iac-prepare` validate their inputs and the shared
  blocking severities (the SCA preparation also validates the grype-db
  contract the prefetch publishes) and compute the complete tool argv;
  `sca` runs `ci/run-sca.sh`:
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
  full-severity JSON (`reports/grype-sca.json`) plus the published SARIF
  — the configuration scan's published SARIF (`reports/trivy-iac.sarif`)
  is its only report file.
- `grype-db` prefetches the Grype vulnerability database into `.grypedb/`
  (`ci/grype-db.sh`: a stamp beside the database marks the last download;
  older or missing — beyond the 18-hour window — means download), shared
  with the `sca` and `supply-chain-vex` jobs through the `grype-db` cache
  (pulled only, never pushed by a gate). Having verified the database it
  produced, the prefetch also publishes the dotenv contract
  `reports/grype-db-ok.env` (`GRYPE_DB_OK=true`) — classified transient
  (`- grype-db transient` in `ci/transient-artifacts.list`), expiring one
  hour after upload. The preparations validate that contract instead of
  the database bytes, so the `sca-prepare` and `supply-chain-vex-prepare`
  jobs declare no `grype-db` cache of their own — two full-database cache
  restores saved per pipeline — and the execution jobs keep consuming the
  database itself (the `sca` and `supply-chain-vex` jobs pull the same
  cache and still fail closed when it holds none). A gate never downloads
  a database itself, and the prefetch job applies no severity threshold of
  its own: it only makes the database available. The Trivy configuration
  scan needs no database.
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
  `reports/grype.json`, `reports/vex.openvex.json`, the CBOM documents
  (`reports/cbom.repo.cdx.json`, `reports/cbom.image.cdx.json`,
  `reports/cbom.cdx.json`), `reports/cosign.pub`,
  `reports/cosign-*.bundle.json`) are published as artifacts (the digest
  pairs, the supply-chain evidence and the CBOM documents even when their
  job fails), so a failing gate keeps its evidence and later stages share it.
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
  `needs:`, hermetically tested under `pnpm test:py`; the CBOM chain joins
  it as the fourth pass: `ci/run-cbom-repo.sh`, `ci/run-cbom-image.sh` and
  `ci/run-cbom-merge.sh` in
  `cbom-repo` → `cbom-image` → `cbom-merge-prepare` → `cbom-merge`):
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
  - The CBOM is the cryptographic bill of materials, in **four passes**:
    `cbom-repo` (cdxgen's `cbom` alias, installed at job start from its
    checksum-verified release; the binary is caxa-packaged and its embedded
    Node runtime links the C++ runtime libraries the Alpine base does not
    ship, so `install-cbom.sh` preinstalls `libstdc++` and `libgcc` from the
    base's own repository — measured on the first run, 2026-12-02)
    catalogues the cryptographic assets of the
    repository source into `reports/cbom.repo.cdx.json`; `cbom-image`
    (CBOMkit-theia, digest-pinned `CBOMKIT_THEIA_IMAGE`) scans the staged
    image **by digest** — certificates, keys/secrets, OpenSSL configuration —
    into `reports/cbom.image.cdx.json`; `cbom-merge-prepare` (the
    `gates.supply_chain cbom` preparation) validates both documents
    (CycloneDX format identity, specVersion 1.6, non-empty content) and
    merges them itself — the stdlib component union into
    `reports/cbom.cdx.json` (cyclonedx-cli's merge is measured to inject
    schema-invalid `"state": "null"` strings into valid inputs, with no
    upstream fix; the merge is gate logic) — and writes the contract
    carrying the complete validation argv; `cbom-merge` (cyclonedx-cli,
    installed from its committed-digest release) validates the merged
    document, whose `--fail-on-errors` exit code is the chain's schema
    verdict. The CBOM is **evidence with no policy
    verdict**: no cryptographic asset found in it (MD5, SHA-1, DES, small
    keys, expired certificates) blocks the pipeline — scanning it is a
    deliberate later change — while a failed generation (a missing, empty,
    or invalid document) blocks, and everything written is published even
    on failure. CBOMkit-theia logs its failure and exits 0, so its wrapper
    never trusts the exit code and fails closed on a missing or empty
    document; the merged document names no digest — the image pass consumes
    the recorded digest, and the CBOM attestation carries the linkage.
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
  - The gate is ordered, fail-closed steps — the catalogue is a merged
    trivial pair (its wrapper guards the digest contract), and the VEX
    matcher and the signing preparations run on `PYTHON_IMAGE` (stdlib
    Python) before their executions (pinned alpine, tool installed at job
    start from its checksum-verified release), chained with `needs:`:
    the catalogue wrapper guards the digest contract and the registry
    variables →
    Syft catalogues the staged digest (both SBOM formats + the native
    catalogue);
    `prepare_vex` validates the catalogue it consumes (it must name the
    recorded digest), the committed VEX, the grype-db contract and the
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
    `--fail-on` exit code (design D3); it validates the merged CBOM the
    same way (CycloneDX identity, specVersion 1.6) and re-publishes it →
    the slim driver generates the ephemeral
    key pair → four attestations → signs the digest → verifies offline. Any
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
    VEX), the three CBOM documents (`reports/cbom.repo.cdx.json`,
    `reports/cbom.image.cdx.json` and the merged, validated
    `reports/cbom.cdx.json`), `reports/cosign.pub` (the public key
    verifying everything), and the four attestation bundles —
    `reports/cosign-sbom-spdx.bundle.json`,
    `reports/cosign-sbom-cdx.bundle.json`,
    `reports/cosign-vex.bundle.json` and `reports/cosign-cbom.bundle.json`
    (one per document, each naming its predicate type and the digest; the
    CBOM's predicate type is the full URI
    `https://cyclonedx.org/capabilities/cbom`, so the per-type bundle fetch
    stays unambiguous beside the SBOM's `cyclonedx` shorthand). The
    signature
    and the attestations themselves are attached to the digest in the
    registry; the bundles are the offline-verifiable evidence.
- The supply-chain
  jobs run on the pinned Alpine base (`ALPINE_IMAGE`) and install their tool
  at job start from a checksum-verified GitHub release: the Syft, Grype,
  Cosign, cdxgen `cbom` and cyclonedx-cli versions live in
  `ci/tool-versions.list` (`SYFT_VERSION`, `GRYPE_VERSION`, `COSIGN_VERSION`,
  `CDXGEN_CBOM_VERSION`, `CYCLONEDX_CLI_VERSION`) and are installed by
  `ci/install-syft.sh`, `ci/install-grype.sh`, `ci/install-cosign.sh`,
  `ci/install-cbom.sh` and `ci/install-cyclonedx-cli.sh`
  —
  alongside Trivy (the pinned `TRIVY_IMAGE` serving the `iac` job), the
  CBOMkit-theia image (the pinned `CBOMKIT_THEIA_IMAGE` serving the
  `cbom-image` job) and buildah
  (the `docker-build` job). The promotion is image-less too: its tool is the
  release-pinned regctl binary (`REGCTL_VERSION` +
  `REGCTL_SHA256` in `ci/tool-versions.list`, installed by
  `ci/install-regctl.sh` into the same pinned Alpine base).
  The release tarball is taken from the project cache when the job restored
  it (one version-keyed cache entry per tool — a version bump changes the
  key), but the release's published checksums file is fetched fresh on every
  run — never cached — and the tarball is verified against it before use
  (`cached_release_asset` in `ci/lib.sh`): a failed checksum fetch, or a
  mismatch against a cached tarball, fails closed naming the tool, exactly
  as a failed download does. The cache only removes a re-download, never a
  verification. The exception is cyclonedx-cli, which publishes no
  checksums sidecar: `install-cyclonedx-cli.sh` verifies the download (and
  the cached copy, identically) against the **committed** digest
  `CYCLONEDX_CLI_SHA256` in `ci/tool-versions.list` — reviewed in-repo with
  the version bump, never fetched at runtime.
- `vexctl` (OpenVEX CLI, mise-pinned `aqua:openvex/vexctl` with release
  checksum verification) authors the statements of `vex/openvex.json` by
  hand. Each statement must carry a `timestamp` — the Grype matcher refuses
  timeless statements (`unable to cascade timestamp from doc to timeless
  statement`). Measured on 2026-12-09: vexctl's in-place rewrite
  re-serializes the whole document and **drops the `detail` fields of every
  existing statement** — the details are the justifications and must not be
  lost. Add the statement with vexctl, then restore the previous
  statements' `detail` fields from the version before the rewrite, or
  hand-author the new statement in the file's established style. To justify
  a new finding, add a statement naming the affected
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
  `check-digests`, `docker-build`, `cbom-repo`, `cbom-image`,
  `cbom-merge-prepare`, `cbom-merge`, `supply-chain-sbom`,
  `supply-chain-vex`, `supply-chain-sign`, `docker-promote`) do not extend
  it, so they never install Node dependencies.

## CI pipeline (GitHub Actions)

`.github/workflows/check.yml`, `.github/workflows/build.yml`,
`.github/workflows/package.yml` and `.github/workflows/secure.yml` are the
second provider adapter: the same provider-agnostic machinery (the
`ci/gates/` preparations, the `ci/run-*.sh` execution wrappers, the pinned
images in `ci/tool-images.env`, the pnpm scripts) scheduled by GitHub
Actions. The check workflow carries the `check` stage, the build workflow
the `build` stage, the package workflow the `package` stage, and the secure
workflow the `secure` stage — the supply-chain evidence chain over the
staged image and the promotion. Every GitLab stage is ported.

- **Job-for-job parity.** Each workflow declares the same jobs as the GitLab
  stage template it mirrors: the check workflow the seven check-stage jobs
  (`lint`, `secrets-prepare` → `secrets`, `check-digests`, `grype-db`,
  `iac-prepare` → `iac`), the build workflow the seven build-stage jobs
  (`build`, `test`, `gate-logic`, `sast-prepare` → `sast`, `sca-prepare` →
  `sca`), the package workflow the single merged-trivial-pair job
  `docker-build` — each running the identical command its GitLab counterpart
  runs (`pnpm lint`, `pnpm build`, `pnpm test`, the two
  `PYTHONPATH=ci python3 -m gates.…` preparations per gate,
  `ci/run-secrets.sh`, `ci/run-iac.sh`, `ci/run-sast.sh`, `ci/run-sca.sh`,
  the `ci/gates` digest guard, the `ci/lint-py.sh` + `ci/test-py.sh` chain,
  the grype-db pair, and `ci/run-docker-build.sh`) with the same dependency
  edges. No gate flag, severity threshold, or exit-code mapping is written
  inline; the wiring suite (`test/gates/test_github_adapter_wiring.py`,
  hermetic, run by `pnpm test:py`) is parameterized over all four
  (workflow, template, job-set) descriptors and enforces the parity, the
  image pins, the in-run twin set and twin parity, and the least-privilege
  frame.
- **Token and triggers.** `permissions: contents: read` at workflow level;
  the job-scoped exceptions are the registry-writing jobs (`docker-build`
  in the package workflow; in the secure workflow `docker-build`,
  `supply-chain-sign` and `docker-promote`), which grant themselves
  `packages: write` at job level, and — secure workflow only — the two
  image-pulling jobs (`cbom-image`, `supply-chain-sbom`), which grant
  themselves `packages: read` at job level. No other job declares a
  permission, no workflow carries a scope at workflow level, and the
  wiring suite refuses any scope outside those five jobs. Triggers
  are `push` and `pull_request` only, `pull_request_target` never used, and
  no repository secret is referenced — a fork's pull request runs the checks
  unprivileged, and on the package and secure workflows its read-only token
  fails the ghcr.io pushes closed (the documented fork-safety consequence: a
  red `docker-build` twin on the fork, the digest and signing chains never
  start, the promotion never runs, while the analysis twins still run and
  publish their evidence). The runner
  is pinned (`runs-on: ubuntu-24.04`), and every action is pinned by full
  commit SHA: `actions/checkout` v7 (`persist-credentials: false`),
  `actions/upload-artifact` v7, `actions/download-artifact` v8,
  `actions/cache` v6 (bumped from v4 after the first run: v4 targets
  Node 20, which the runner deprecates; v6.1.0 targets Node 24 natively).
- **Contracts travel as data.** GitLab injects a preparation's dotenv report
  natively; GitHub has no equivalent. The preparations upload their contracts
  (`reports/secrets.env`, `reports/iac.env`, `reports/sast.env`,
  `reports/sca.env`) as named artifacts, the gate jobs download them by name,
  and the committed loader (`ci/load-contract.sh`) appends their single-line
  `KEY=VALUE` lines to `$GITHUB_ENV` verbatim — never sourced, failing closed
  naming the missing artifact or the offending line, and carrying no gate
  policy of its own.
- **Every job runs in its pinned image.** Every image reference in the
  workflow is the literal digest-pinned reference of `ci/tool-images.env`
  — GitHub rejects the `env` context in `container.image` (measured at the
  first push, 2026-12-03), so the workflow carries no `env:` block and the
  wiring suite enforces the single-source parity entry-for-entry instead.
  Where the runner
  can host the image, the job is a `container:` job (the Node, Python and
  Trivy images), clearing the entrypoint of the tool-entrypoint image
  (Trivy — the twin of GitLab's `entrypoint: [""]`). Where it cannot —
  measured on the first run: the pinned Alpine base is musl and ships no
  bash (`grype-db`, and in the build workflow `sca`, which runs the same
  fallback shape with grype installed through the writable bin mount), the
  Kingfisher image's container user cannot write the runner's file-commands
  directory (`secrets`), the Semgrep image is musl without bash
  (`sast`), and the pinned buildah image's user-namespace setup is refused
  inside the job container (`docker-build` in the package workflow,
  measured at the first real run, 2026-12-08:
  `unshare(CLONE_NEWUSER): Operation not permitted`) — the job runs on the
  GitHub-hosted runner and invokes the same
  digest-pinned image through the container runtime, with the image's
  entrypoint cleared (the Kingfisher entrypoint IS the tool; buildah's too),
  in one
  invocation that chains the committed scripts, with the workspace mounted
  read-only and only the directories the job must write mounted read-write
  over it: the scanner never writes into the project. Three measured
  accommodations make the writes work: the writable directories are
  pre-created runner-owned (a cache-restore miss leaves no directory, and
  docker would create the mount point root-owned, unwritable by the runner
  uid), the report directory is opened for the image's own uid
  (`chmod 0777 reports` — Kingfisher's `app` user writes the SARIF), and
  the grype-db and sca containers run as the runner's own uid with grype
  installed through a writable bin mount (grype creates its database
  directory 700-root, which the cache save's tar cannot read otherwise).
  The buildah container's measured accommodation is different in kind: the
  runner's Docker confinement refuses the user-namespace setup buildah
  needs (`unshare(CLONE_NEWUSER)`) even in a plain `docker run` — measured
  locally on the same daemon, `--security-opt seccomp=unconfined` alone is
  still refused; the pair with `--security-opt apparmor=unconfined` lets
  the build through, and the real run of 2026-12-08 froze the pair.
  The `sast` job additionally passes the PyYAML tracking pin into the
  container by name (`PYYAML_VERSION`, the same tracking pin the GitLab
  template carries: a package is not an image and carries no digest), and
  the two diff-scoped tool jobs (`secrets` in the check workflow, `sast` in
  the build workflow) check out the full history (`fetch-depth: 0`):
  measured on the runs of 2026-12-04, the default shallow checkout lacks the
  pull request's base commit object, which the tools' own baseline handling
  (semgrep's `--baseline-commit`, kingfisher's `--since-commit`) resolves
  through git inside the container.
- **Concurrency.** A newer run on the same ref cancels the outdated
  in-progress one (`concurrency` with `cancel-in-progress: true`), and it
  needs no operator project setting. The documented deviation: GitLab's
  cancel-everything-on-first-failure (`on_job_failure: all`) has no GitHub
  equivalent — a failing job marks the run failed but in-flight siblings run
  to completion.
- **The prefetch twin (the build workflow's second documented deviation).**
  GitLab declares the cross-stage `grype-db` need in the single pipeline
  graph; GitHub Actions expresses `needs` only within one workflow run, so
  the build workflow declares its own `grype-db` prefetch job — the
  identical twin of the check workflow's (the same committed script pair, no
  verdict of its own) — and `sca-prepare` needs it within the workflow,
  `sca` needs both it and `sca-prepare`: the only way the GitLab edge
  survives as a real, fail-closed dependency. The same-run handoff rides a
  run-scoped artifact: the twin publishes the database it produced
  (`if-no-files-found: error`, `retention-days: 1`) and its consumers
  download it by name. The measured reason (runs of 2026-12-04): the
  platform's cache is best-effort and cannot carry the handoff — the two
  workflows' twins race the shared key's reservation (the loser's save is a
  warning that leaves no entry), an entry existing outside the run's restore
  scope skips the save globally, and even a save key the build workflow alone
  declares left the consumers without the database. The cache stays where it
  is reliable: the twin restores the shared `grype-db` entry for the
  committed script's 18-hour restore-plus-early-exit, and carries no cache
  save of its own — the check workflow's twin maintains the shared entry, so
  a lost save costs only a redundant download on a later run. The prefetch
  wrapper itself learned the third measured fact: **a stamp is not a
  database** — a cache directory holding the stamp alone (a partial restore,
  or a save a failed consumer job's post-step still wrote) is treated as
  holding no database, and the download runs; the shared entry self-heals
  when the check workflow's uncontended twin rewrites it.
- **The package stage and its ghcr.io push.** The package workflow's
  `docker-build` job mirrors the GitLab stage's merged trivial pair: the
  unchanged `ci/run-docker-build.sh` builds the committed Dockerfile with
  buildah (no daemon, `STORAGE_DRIVER: vfs`, `BUILDAH_ISOLATION: chroot`),
  pushes `:staging` to the platform registry, and records the
  registry-retained digest. The registry is ghcr.io with the per-job
  workflow token — the GitHub twin of GitLab's ephemeral
  `CI_REGISTRY_USER`/`CI_REGISTRY_PASSWORD` pair, minted for the job and
  revoked at job end, never stored: the job env maps
  `CI_REGISTRY=ghcr.io`, the literal lowercase image path
  (`ghcr.io/woyuen/demo-pipeline` — ghcr refuses uppercase paths), the
  actor as the user, and `${{ github.token }}` as the password, passed
  into the build container by name. Measured on the first real run
  (2026-12-08): the push job passes — build, login and staging push all
  succeed with the per-job token (no one-time package setting was needed).
  The digest evidence (`reports/image-digest.txt` and the dotenv contract
  `reports/image.env`) is published as the named artifacts `image-digest`
  and `image-digest-contract` with `if: always()`, so a job that fails
  after the registry retained a digest still carries the handoff the
  secure workflow downloads by name and loads with `ci/load-contract.sh`
  (measured 2026-12-09).
- **The secure stage: in-run twins, the evidence chain, the promotion.**
  The secure workflow mirrors the GitLab secure template's ten jobs
  (`cbom-repo`, `cbom-image`, `cbom-merge-prepare` → `cbom-merge`,
  `supply-chain-sbom`, `supply-chain-vex-prepare` → `supply-chain-vex`,
  `supply-chain-sign-prepare` → `supply-chain-sign`, `docker-promote`) over
  the identical committed commands, and redeclares the cross-stage
  producers as in-run twins (the package workflow's documented deviation
  generalized): `docker-build` (the byte-identical twin of the package
  job), `grype-db` (the prefetch twin, restore-only), and the four
  analysis pairs (`sast-prepare` + `sast`, `secrets-prepare` + `secrets`,
  `sca-prepare` + `sca`, `iac-prepare` + `iac`) — the price of GitHub's
  run-scoped artifact boundary, since the promotion's in-job audit needs
  the four analysis SARIFs and the staged digest inside one run. The twins
  are copies and the copy is enforced: the wiring suite's twin-parity
  check compares each twin with its standalone counterpart in
  `package.yml`/`build.yml`/`check.yml` entry for entry, so a drifted copy
  fails `pnpm test:py`. The staged digest travels by name from the twin's
  `image-digest`/`image-digest-contract` artifacts, loaded as data by
  `ci/load-contract.sh` into every image-consuming job; the CBOM, SBOM,
  matcher and signing documents upload under their own names with
  `if: always()` — a failing gate keeps its evidence (measured live the
  same day: the matcher's blocking exit still published its reports) —
  and the promotion downloads the wrapper's complete audited evidence set
  by name into `reports/` before the audit runs. The promotion runs in the
  pinned Alpine base through the runtime fallback (the grype-db shape —
  `ci/install-regctl.sh` and `ci/run-docker-promote.sh` chained in one
  invocation, the workspace read-only, only `reports/` and the tarball
  cache mounted read-write over it) and
  publishes the pushed digest either way. Measured on the first real run
  (2026-12-09, push event, every job green): theia hosted its container
  form; the same-run ghcr pull worked with the sibling jobs'
  `packages: read` token (no one-time package setting); Cosign's four
  attestation pushes and the digest signature succeeded with the per-job
  workflow token; and the promotion's copy published the commit-SHA tag
  with the retained digest matching the staged one (skopeo's copy, at the
  time of the measurement — the promotion's tool is the release-pinned
  regctl binary since the regctl change).
- **SARIF evidence.** `secrets` publishes `reports/kingfisher.sarif`, `iac`
  publishes `reports/trivy-iac.sarif`, `sast` publishes
  `reports/semgrep.sarif`, and `sca` publishes `reports/grype-sca.json` and
  `reports/grype-sca.sarif` as artifacts with `if: always()`, so a blocking
  verdict still carries its evidence. In the secure workflow the same
  always-publish covers the CBOM documents, the SBOM set, the matcher's
  reports, the signing evidence (the public key and the four attestation
  bundles) and the pushed digest, each under its own name.
- **Artifact retention: the one-day fallback and the cleanup beside it.**
  GitHub's retention floor is one day, so every transient upload — the
  seven contract uploads (`secrets-contract`, `iac-contract`,
  `sast-contract`, `sca-contract`, `cbom-contract`, `vex-contract`,
  `sign-contract`), the pre-validation `cbom-merged` document, and the
  `grype-db` transport — declares `retention-days: 1`, while no evidence
  upload (the reports, documents, bundles, digest records) declares any
  retention and keeps the platform default. The wiring suite enforces the
  classification entry for entry against `ci/transient-artifacts.list`,
  the same committed file the GitLab templates and the
  [cleanup workflow](#the-cleanup-run) consume — the two providers cannot
  drift. The one-day floor is only the fallback: the cleanup workflow
  deletes exactly these names minutes after each stage workflow completes,
  whatever its conclusion, so transient bytes normally live minutes, not
  the day the platform forces as a worst case.

### The cleanup run

GitHub has no sub-day retention, so `.github/workflows/cleanup.yml` runs
beside the one-day fallback: it triggers on `workflow_run` over exactly the
four stage workflows (`check`, `build`, `package`, `secure`) with
`types: [completed]` — success **and** failure — and prunes the completed
run's transient artifacts minutes after the run ends. The trigger never
touches the triggering run's recorded conclusion: a failing cleanup is
visible only as its own failed run.

- **Least privilege.** The workflow grants nothing at workflow level
  (`permissions: {}`); its single job grants only `actions: write` at job
  level — the artifact-management scope — and every action it uses
  (the checkout) is pinned by full commit SHA like the other workflows'. A
  fork pull request is unaffected beyond intent: the cleanup's workflow
  file lives on the default branch and runs with the repository's token,
  deleting only that completed run's transient names.
- **The deletion list is one committed source.** The wrapper
  (`ci/run-cleanup.sh`, POSIX sh, the `run-*.sh` family) consumes
  `ci/transient-artifacts.list` as its only deletion list: it lists the
  completed run's artifacts through the Actions REST API
  (`gh api`) and deletes exactly the names classified `transient` there.
  Evidence is never touched — a failing gate's reports stay downloadable
  after the cleanup — and no artifact of any other run is addressed.
- **Fail-closed guards.** The wrapper names and refuses every missing
  input before anything is listed: the triggering run id, the API base,
  the repository, the token variable, the classification file, and the
  `gh` client itself.
- **The `gh` client is a tracking dependency.** The cleanup runs on the
  hosted runner with the platform's own `gh` CLI — runner-provided, not a
  digest-pinnable image (the PyYAML apk precedent: a package is not an
  image and carries no digest). The token reaches the client through its
  `GH_TOKEN` environment variable only, never an argument.
- **Standing act limitation:** `workflow_run` never fires under the local
  emulation (`act` does not run this trigger type), so the cleanup's real
  behavior — the listing, the deletion, the evidence left intact — is
  proven on real provider runs only, like every other platform fact on
  this page.

### The verification key in the registry

The signing job's public key (`reports/cosign.pub`) is published only as a
CI artifact by default — and CI artifacts expire (the sections above). The
registry's signature and attestations are verifiable only with that key,
so the promotion — the pipeline's only publisher — moves it to the durable
place before anything is published (prune-transient-artifacts, design D4):

- **Subject linkage.** After the evidence audit and before the copy, the
  promotion pushes the audited `reports/cosign.pub` into the same registry
  as an OCI artifact (`regctl artifact put --artifact-type
  application/vnd.demo-pipeline.cosign.pub --file reports/cosign.pub
  --subject <registry image path>@<staged digest>`, regctl 0.12.0) whose
  **subject is the staged digest** — the same digest the scan consumed and
  the promotion publishes. The key is linked to the immutable digest, not
  to a mutable tag, and the push rides the promotion job's existing
  ephemeral registry credentials (no other credential exists for it).
- **The fresh-output check.** The promotion then fetches the key artifact
  back (`regctl artifact get --subject <staged digest> --filter-artifact-type
  application/vnd.demo-pipeline.cosign.pub`) and compares it byte for byte
  with the audited key; a failed push, a missing or empty fetch, or
  differing bytes exits non-zero **before the copy** — no `<commit SHA>`
  tag is ever published without its verification key in the registry. The
  hermetic promotion suite (`test/gates/test_docker_promote.py`, stubbed
  regctl) proves the call order and every fail-closed sample.
- **Retrieval after the CI artifacts expire.** A third party verifies the
  registry's signature and attestations with registry credentials alone:

  ```sh
  regctl artifact get \
    --subject "ghcr.io/woyuen/demo-pipeline@sha256:<promoted digest>" \
    --filter-artifact-type application/vnd.demo-pipeline.cosign.pub
  ```

  The command is the same subcommand the promotion itself verified its
  push with (`regctl artifact get --subject … --filter-artifact-type …`,
  verified against the pinned regctl 0.12.0 release sources). The
  publication lives in the provider-agnostic `ci/run-docker-promote.sh`,
  so both registries (the GitLab Container Registry and ghcr.io) hold the
  key artifact linked to their promoted digest.

### Refreshing the GitHub adapter's pins

- **Action SHAs.** The four actions are pinned by full commit SHA, resolved
  against the official repositories. To bump a pinned major tag (never a
  mutable reference), resolve the tag to the commit it points to and update
  the `uses:` lines:

  ```sh
  git ls-remote https://github.com/actions/checkout 'refs/tags/v7*'
  # the tag line's SHA is the commit to pin; repeat for
  # upload-artifact (v7), download-artifact (v8) and cache (v6)
  ```

  An action bump is an explicit reviewable change, like an image digest: land
  it, and let the hooks and one real run re-prove the workflow
  (`mise exec -- check-jsonschema --builtin-schema vendor.github-workflows
  .github/workflows/check.yml`, the same command for
  `.github/workflows/build.yml`, `.github/workflows/package.yml` and
  `.github/workflows/secure.yml`, then `pnpm test:py`).
- **Image digests now live in five places.** A digest refresh (see
  "Refreshing a pinned image digest") updates `ci/tool-images.env` (the
  single source), the GitLab root `variables:` block, and the job image
  references of the four GitHub workflows — `check.yml`, `build.yml`,
  `package.yml` and `secure.yml` (their containers and runtime
  invocations) — in one reviewable change; all four adapters' wiring
  suites fail until everything matches the pinned file.
- The workflow is schema-checked in `pre-commit` (staged
  `.github/workflows/*.yml` against the vendored `vendor.github-workflows`
  builtin, the same pinned `check-jsonschema`), so a malformed workflow is
  caught before it reaches the provider.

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

### Local pipeline emulation

Before pushing, the adapters themselves are exercisable locally — the needs
graph, the contract transport, and the unchanged committed wrappers run with
the same tools the pipeline jobs run:

```sh
pnpm ci:local [jobs…]    # GitLab: gitlab-ci-local over .gitlab-ci.yml + ci/templates/
pnpm ci:local:gh [jobs…] # GitHub: act over .github/workflows/*.yml
```

With no argument every job runs; job names select a subset (they are passed
through to the emulator untouched). Both entries are thin, policy-free
wrappers (`ci/local-gitlab.sh`, `ci/local-github.sh`): each guards its
prerequisites fail-closed — the container runtime reachable, the pinned
emulator resolvable through mise, its emulation images present in
`ci/tool-images.env` — naming what is missing, then composes the emulator
invocation and propagates its exit code. A failing emulated job fails the
entry. No digest literal appears in any wrapper or package script; the
emulation images (`LOCAL_REGISTRY_IMAGE`, `ACT_RUNNER_IMAGE`,
`ACT_NODE_IMAGE`) are pinned in the same single file and refreshed by the
same ["Refreshing a pinned image digest"](#refreshing-a-pinned-image-digest)
procedure. The git hooks never invoke an emulator: the pre-commit and
pre-push gates keep running through `ci/gates/local.py`.

#### The GitHub entry

`pnpm ci:local:gh` needs docker and the mise-provisioned act pin. The wrapper
reads the pinned `ACT_RUNNER_IMAGE` (act's `-P` mapping for the workflows'
`ubuntu-24.04` label — the mapping that also suppresses act's first-run
default-image prompt, so no act configuration file is created), seeds act's
persistent `act-toolcache` volume with node for both libc worlds (the glibc
node extracted from the pinned `NODE_IMAGE`, the musl one from the pinned
`ACT_NODE_IMAGE`, plus a generated libc-detecting launcher — act's
JavaScript actions exec node inside the job container and the workflow
images lack it, and act's CLI container options are ignored for jobs that
declare `container:`), and extends the emulated PATH so the launcher is
found. act auto-detects and bind-mounts the docker daemon socket into every
emulated job by default (the workflows' fallback jobs run docker on the
runner through it). No local registry is started. The package workflow's
`docker-build` job cannot be exercised locally at all — measured on its
first attempt (2026-12-08): act fails to create the job container before
any step (`failed to create container: 'no command specified'` — the
pinned buildah image declares no `CMD`, and act creates `container:` job
containers with a fixed entrypoint and no command), on top of the
JavaScript-step limitation below and with no delivery path for the
registry variables into a `container:` job (`--container-options` is
ignored there; the workflow env pins ghcr.io by design). The real run is
the package job's proof.

Measured divergences of act (0.2.99), verbatim where quoted, recorded
2026-12-08:

- act runs the selected job's `needs:` chain first (`pnpm ci:local:gh sast`
  starts with `sast-prepare`), fetches the referenced actions from
  github.com on demand, runs the job containers with the workflows' own
  pinned images on host networking, uses a synthetic `GITHUB_TOKEN` (no
  OIDC, no real token), and its artifact and cache handling are its own.
- act's `--job` flag takes exactly one job name (repeating it finds no
  stages), so requested job names run as sequential act invocations,
  stopping at the first failure. A job name that exists in both workflows
  selects act's first match (`-j grype-db` runs the build.yml twin and
  silently skips the check.yml one; `-j docker-build` selects the package
  workflow's job).
- **The local GitHub run cannot complete on this toolchain.** The
  workflows' JavaScript steps (`actions/upload-artifact`,
  `actions/cache`, `actions/download-artifact`) fail with
  `Input does not meet YAML 1.2 "Core Schema" specification:
  include-hidden-files` (then `overwrite`, and the same class for the
  cache/download actions' boolean inputs) — act's own embedded
  `@actions/core` validation rejects the boolean inputs the real runner
  would materialize from the actions' `action.yml` defaults. No act
  option bypasses it (`--env` is deleted for `uses:` steps,
  `--container-options` is ignored for jobs declaring `container:`, and
  there is no input-validation skip flag). Measured at the docker API:
  hyphenated env names do reach container processes, so the gap is in
  act's delivery, not the container runtime.

**Fidelity boundary — what a local run proves and what it does not.** A
local run exercises the adapter's _structure_: the `needs:` graph, the
contract transport (dotenv artifacts consumed as data), the unchanged
committed wrappers (`ci/run-*.sh` byte for byte), and fail-closed behavior.
It never proves the platform's measured behavior: the runner's privilege and
uid accommodations, the file-command permissions, the cache semantics, and
the job token's real permissions are facts of real provider runs.

**What the GitHub entry proves locally today, and what it does not.** The
fail-closed guards, the job-name selection, and the emulator's exit-code
propagation — the behavior hermetically tested in
`test/gates/test_local_github.py` — plus structural inspection of the
workflows (`act --list`). The JavaScript steps above are act-blocked (and
the package job's container is act-uncreatable), so a
full green GitHub run — and with it any claim about the workflows' behavior
under act — waits for an act fix; the wrapper is ready for it as-is. As
everywhere on this page: platform facts (the runner's privilege and uid
accommodations, the file-command permissions, the cache semantics, the
token's real permissions) are proven on real provider runs only.

#### The GitLab entry

`pnpm ci:local` needs docker and the mise-provisioned pins (`mise install`
provisions `gitlab-ci-local` and a static `rsync`). The wrapper starts the
pinned `LOCAL_REGISTRY_IMAGE` on `127.0.0.1:5000` under a fixed container
name, exports `CI_REGISTRY=127.0.0.1:5000` and dummy credentials (composed
at run time, committed nowhere) into the emulated job environment, stops the
container when the run ends, and fails closed naming port 5000 if it is
already in use. The committed `ci/run-docker-build.sh` runs unchanged: the
image is built and staged into the local registry exactly as the job does it
in CI.

Measured on the first local run (2026-12-08, gitlab-ci-local 4.77.1,
pinned images as committed):

- `gitlab-ci-local` syncs tracked files into its isolated build directories
  with `rsync` on the host (dying with `rsync: command not found` without
  it). No aqua/mise backend carries rsync, so a checksum-pinned static
  binary (perryflynn/static-binaries, sha256 recorded in `mise.toml`)
  supplies it.
- The emulator's job container runs with `--privileged`: buildah's
  user-namespace setup is otherwise refused
  (`unshare(CLONE_NEWUSER): Operation not permitted`); the real runner's
  privilege configuration is the platform fact a local run never claims.
- The job container runs on the host network (`--network host`): its own
  `127.0.0.1` is not the host's, so the loopback registry is otherwise
  unreachable from the build job.
- The registry is plain HTTP on the loopback interface; buildah refuses it
  by default, and the pinned buildah image does not honor the
  `CONTAINERS_REGISTRIES_CONF`/`REGISTRIES_CONF` environment overrides
  (measured: the containers stack loads only
  `/etc/containers/registries.conf`), so the wrapper mounts a generated
  insecure-registries conf there, read-only, in every emulated job. The
  conf is v2 format — the containers stack rejects
  v1 (measured: "registries.conf must be in v2 format but is in v1"). It is
  a generated host temporary file — committed nowhere, outlived by nothing.

gitlab-ci-local's own output, verbatim and expected (not silenced): it warns
about overriding the predefined variables `CI_REGISTRY,CI_REGISTRY_IMAGE`
("Avoid overriding predefined variables … [CI_REGISTRY,CI_REGISTRY_IMAGE] as
it can cause the pipeline to behave unexpectedly") — the local entry
provides exactly what the pipeline provides per job in CI — and notes it
"Unable to retrieve default remote branch, falling back to `main`" when the
checkout has no remote. Notably, this gcl version emitted no unsupported-key
warning for `workflow: auto_cancel` (the design's open question — measured
silent).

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
`<registry image path>@sha256:<digest>` from the registry, the
supply-chain evidence jobs produce the signed SBOM, VEX and CBOM evidence for that same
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
  --entrypoint /bin/sh \
  -e CONTAINERS_STORAGE_CONF=/work/reports/format-trial/storage-build.conf \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/registry.crt \
  -e BUILDAH_ISOLATION=chroot \
  -e CI_REGISTRY=localhost:5000 \
  -e CI_REGISTRY_IMAGE=localhost:5000/trial/build \
  -e CI_REGISTRY_USER=ci-user \
  -e CI_REGISTRY_PASSWORD="<per-job ephemeral password>" \
  -v "$PWD:/work" -w /work \
  "$(grep '^BUILDAH_IMAGE=' ci/tool-images.env | cut -d= -f2-)" \
  ./ci/run-docker-build.sh

# the ground truth: the digest the registry retained for the staged image
curl -sI --cacert reports/format-trial/tls/registry.crt \
  "https://localhost:5000/v2/trial/build/manifests/staging" \
  -H "Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
# the same value the build script recorded (reports/image-digest.txt):
TRIAL_DIGEST=<the Docker-Content-Digest the curl above returned>

# the promotion: the pinned Alpine base through the runtime fallback (the
# promotion job's own shape) — regctl installed at job start by the
# committed-digest installer, one registry-to-registry regctl image copy
# from the staged digest to the commit tag, then the wrapper re-reads the
# digest the registry retains for the tag (regctl manifest get) and compares
# it against the staged digest. The trial registry's self-signed CA rides a
# combined bundle (the trial CA appended to the pinned base's own CA
# bundle, mounted over /etc/ssl/certs/ca-certificates.crt — the base's
# busybox wget validates the release download against it, and SSL_CERT_FILE
# carries it to regctl; in CI the registry's certificate is public and
# neither is needed). Hand-set contract values (the audit needs the CI
# evidence set; a GitLab job receives them injected).
TRIAL_COMMIT=$(git rev-parse HEAD)
mkdir -p reports .tarball-cache
cat /etc/ssl/certs/ca-certificates.crt reports/format-trial/tls/registry.crt \
  > reports/format-trial/tls/ca-bundle.crt
docker run --rm --network host \
  -v "$PWD/reports/format-trial/tls/ca-bundle.crt":/etc/ssl/certs/ca-certificates.crt:ro \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/ca-bundle.crt \
  -e CI_REGISTRY=localhost:5000 \
  -e CI_REGISTRY_IMAGE=localhost:5000/trial/build \
  -e CI_REGISTRY_USER=ci-user \
  -e CI_REGISTRY_PASSWORD="<per-job ephemeral password>" \
  -e CI_COMMIT_SHA="$TRIAL_COMMIT" \
  -e IMAGE_DIGEST="$TRIAL_DIGEST" \
  -v "$PWD":/work:ro \
  -v "$PWD/reports":/work/reports \
  -v "$PWD/.tarball-cache":/work/.tarball-cache \
  -w /work \
  "$(grep '^ALPINE_IMAGE=' ci/tool-images.env | cut -d= -f2-)" \
  sh -c 'ci/install-regctl.sh && ci/run-docker-promote.sh'
# Measured (2026-12-09, regctl 0.12.0): the copy preserved the staged digest
# exactly — the registry retained sha256:<the staged digest> for the commit
# tag (re-read by the wrapper and confirmed against the registry's
# Docker-Content-Digest), reports/pushed-image-digest.txt and
# reports/pushed-image.env record it, and the wrapper exits 0.

# the fail-closed sample: wrong credentials fail the authentication before
# anything is addressed (an htpasswd-protected throwaway registry, so the
# ping rejects the login); the wrapper exits non-zero, no copy runs, and no
# pushed-digest artifact is published as evidence of success
htpasswd -Bbn trial-user "<per-job ephemeral password>" > reports/format-trial/auth/htpasswd
docker run -d --name trial-registry-auth -p 127.0.0.1:5001:5000 \
  -e REGISTRY_HTTP_ADDR=0.0.0.0:5000 \
  -e REGISTRY_HTTP_TLS_CERTIFICATE=/certs/registry.crt \
  -e REGISTRY_HTTP_TLS_KEY=/certs/registry.key \
  -e REGISTRY_AUTH=htpasswd \
  -e REGISTRY_AUTH_HTPASSWD_REALM="trial" \
  -e REGISTRY_AUTH_HTPASSWD_PATH=/auth/htpasswd \
  -v "$PWD/reports/format-trial/tls:/certs:ro" \
  -v "$PWD/reports/format-trial/auth/htpasswd:/auth/htpasswd:ro" \
  registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373
docker run --rm --network host \
  -v "$PWD/reports/format-trial/tls/ca-bundle.crt":/etc/ssl/certs/ca-certificates.crt:ro \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/ca-bundle.crt \
  -e CI_REGISTRY=localhost:5001 \
  -e CI_REGISTRY_IMAGE=localhost:5001/trial/build \
  -e CI_REGISTRY_USER=trial-user \
  -e CI_REGISTRY_PASSWORD="definitely-wrong-password" \
  -e CI_COMMIT_SHA="$TRIAL_COMMIT" \
  -e IMAGE_DIGEST="$TRIAL_DIGEST" \
  -v "$PWD":/work:ro \
  -v "$PWD/reports":/work/reports \
  -v "$PWD/.tarball-cache":/work/.tarball-cache \
  -w /work \
  "$(grep '^ALPINE_IMAGE=' ci/tool-images.env | cut -d= -f2-)" \
  sh -c 'ci/install-regctl.sh && ci/run-docker-promote.sh'
# exits non-zero: "promote: registry authentication failed for 'localhost:5001'"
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
directory cataloger is lockfile-only on syft 1.57.2). Measured on the first
run after the `grype-db` artifact handoff landed (2026-12-08): within the
`dir:.` target the go-module binary cataloger also reads the modules linked
into the scanner's own binary, so the scan scope excludes the job scratch
directories the `sca` container itself creates — `.grype-bin/` (the writable
bin mount), `.grypedb/` (the prefetched database) and `.tarball-cache/` (the
release tarballs); without it the gate blocked on its own grype binary (a
HIGH advisory with no fix version published). These are scan-scope
exclusions only: vulnerability exclusions remain the committed VEX
statements. The trial:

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
   `docker-build` job; Alpine serves
   the `grype-db`, `sca`, supply-chain and promotion jobs; `python:3.13-slim` is
   `PYTHON_IMAGE`, the host of every gate preparation and the gate-logic
   tests; CBOMkit-theia (`ghcr.io/cbomkit/cbomkit-theia`) is
   `CBOMKIT_THEIA_IMAGE`, the host of the `cbom-image` job), or every job
   `image:` line in `.gitlab-ci.yml`
   that reuses the Node build image — and commit the change for review.
   Every digest is now declared in five places and they must move
   together: the pinned file `ci/tool-images.env` (the single source),
   the GitLab root `variables:` block, and the job image references of
   the four GitHub workflows, `check.yml`, `build.yml`, `package.yml`
   and `secure.yml` (their containers and runtime invocations) — all
   four adapters' wiring suites fail until everything matches the pinned
   file. For quay.io images, measure the registry's rebuild behavior
   first: the `skopeo/stable` stream used to rebuild its tags — including
   the versioned ones — and garbage-collect the previously pinned
   manifests (measured twice, 2026-12-08 and 2026-12-09, the runner's
   pull 404ing each time); that stream left the pipeline with the regctl
   change (the promotion installs its tool from a GitHub release), and the
   remaining quay.io pin (`buildah/stable`) is the one the discipline
   still guards: re-resolving the digest is the refresh, and a recurring
   rebuild-and-GC pattern there would re-open the install-script question
   for that tool too.
   A supply-chain tool version bump is the same kind of reviewable change:
   bump the version in `ci/tool-versions.list` (`SYFT_VERSION`,
   `GRYPE_VERSION`, `COSIGN_VERSION` or `CDXGEN_CBOM_VERSION`; the
   installers (`ci/install-*.sh`) verify the downloaded artifact against
   the release's published checksums file at job start — and for
   cyclonedx-cli, `CYCLONEDX_CLI_VERSION` and `CYCLONEDX_CLI_SHA256`
   **together**, since the committed digest is that release's integrity
   pin). The cdxgen and cyclonedx-cli binaries need more of the runtime
   than the Alpine base ships — the C++ runtime libraries (`libstdc++`,
   `libgcc`) and, for the .NET cyclonedx-cli, ICU (`icu-libs`) — and both
   installers preinstall them from the base's own repository at job start
   (`ensure_apk_packages` in `ci/lib.sh`; measured on the first run,
   2026-12-02; no-op where no package manager exists, and the
   checksum/digest verification stays fail-closed). regctl is the same
   kind of bump with no sidecar: bump `REGCTL_VERSION` and `REGCTL_SHA256`
   **together** (the committed sha256 digest of the `regctl-linux-amd64`
   release asset — the release publishes no checksums file;
   `install-regctl.sh` verifies the download and the cached copy against
   it before anything is installed). The binary is static: no runtime
   libraries to preinstall.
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
   the promotion must refuse a mismatched digest. A buildah bump always
   re-runs the whole build: the storage is ephemeral and cold, so every
   bump re-downloads the base layers and re-runs every step. For a regctl
   version/digest bump, re-run the promotion (the trial commands above):
   the copy must preserve the staged digest, the authentication failure
   must still fail the wrapper closed, and the retained-digest read must
   still equal the staged digest. For a supply-chain tool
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
`SEMGREP_RULES_SHA` in `ci/semgrep-rules.list` (the mandatory pin is the
only revision mechanism — the cache key changes with it) and re-running
`python3 ci/gates/local.py sast` without
a baseline (whole-tree scan). `vexctl` (OpenVEX authoring for
`vex/openvex.json`) is mise-pinned through the aqua backend, which verifies
the GitHub release checksums; the supply-chain job applies and attests these
statements in CI.
