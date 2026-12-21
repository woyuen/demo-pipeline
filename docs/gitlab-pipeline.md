# The GitLab adapter

## CI pipeline (GitLab)

`.gitlab-ci.yml` is a thin provider adapter: every job body is a single call
to a `pnpm` script or a shared `ci/common/` script, so local and CI run the same
commands. The provider-agnostic core lives under `ci/common/` (the Python
gate package, the execution wrappers, the installers and their pin files),
the GitLab adapter's job modules under `ci/gitlab/`, and the GitHub
adapter's own plumbing under `.github/scripts/`. Every tool-executing gate
is preceded by a **preparation** job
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
| `check`   | `lint`, `secrets-prepare` → `secrets`, `check-digests`, `governance`, `iac-prepare` → `iac`, `grype-db`                                                                                                                  |
| `build`   | `build`, `test`, `gate-logic`, `sast-prepare` → `sast`, `sca-prepare` → `sca`                                                                                                                                            |
| `package` | `docker-build` (merged trivial pair, `needs: []`)                                                                                                                                                                        |
| `secure`  | `cbom-repo` (`needs: []`), `cbom-image`, `cbom-merge-prepare` → `cbom-merge`, `supply-chain-vex-prepare` → `supply-chain-vex`, `supply-chain-sign-prepare` → `supply-chain-sign`, `docker-promote` (merged trivial pair) |

The image flow is **stage → scan → evidence → promote** (design D1), with the
scan meaning the Grype matcher pass over the Syft catalogue of the staged
digest:

### One pipeline per commit state

The root declares the dedup `workflow: rules`: merge-request pipelines for
change requests **opened within this project**, branch pipelines only for
the default branch, and an open merge request suppressing the branch
pipeline — a commit state starts at most one pipeline on each provider.
The same-project guard (restrict-fork-mr-pipelines, 2026-12-21) exists
because the merge request pipeline runs on the shared runners whose
~400-minute monthly budget belongs to the trunk: a fork's merge request
starts **no pipeline at all** — it would spend the trunk's minutes for a
change request this flow never merges (GitHub is the single merge
authority). A fork's contribution is verified where the design already
pays for it: the GitHub pull_request run (free on a public repository)
and the trunk run on the ported `main`. Two tradeoffs are accepted with
the recipe:

- **A branch push without an open merge request starts no pipeline.** The
  feedback moves to the change request: open (or update) the merge request
  and its pipeline runs the full chain for that state.
- **A merge-request run promotes under the platform's merge-request SHA** —
  on GitLab the source-branch tip (`CI_COMMIT_SHA` of the merge-request
  pipeline). The published tag always identifies exactly what that run
  built and scanned; the trunk run promotes under the trunk SHA. The
  GitHub twin documents the same asymmetry with the merge-commit SHA its
  `pull_request` run carries.

### Network isolation of the offline-capable gates

The gates whose tools need no network once their inputs are local run with
network access disabled (design D1 of the pipeline-isolation change); the
classification is committed data
(`ci/common/gates/network-isolation.list`) — the isolated, residual and
networked-by-design sets per provider, asserted by both wiring suites:

- **GitHub**: the scan invocation passes the `image-run` composite's
  `network: none` input, which reaches the inner container as
  `--network none`. The five installer-chained gates (static analysis,
  dependency scan, VEX matcher, repository CBOM, CBOM merge) split into a
  networked **provision** step — the tool installer or rule-set build,
  writing into the mounted bin/cache directories — and an isolated
  **scan** step; the configuration-scan job converted from the
  container-job form to the runtime-invocation form so its scan can be
  isolated. The clean pair (secrets, configuration scan) isolates in one
  step.
- **GitLab: the committed residual covers every offline-capable gate.**
  GitLab's Docker executor has no per-job network mode — and the runner's
  `network_mode` is global to the helper and build containers **alike**
  (verified in the runner source, 2026-12-10: `createHostConfig` serves
  both), so a runner isolated enough to scan would be too isolated to
  clone: the dedicated network-isolated runner the change first wired is
  refuted at the source level. All seven offline-capable gates are the
  committed residual with their reasons — the five installer-chained
  containers (provision and scan cannot split inside one container) and
  the two clean scans (no per-job network mode exists). The considered
  alternative stays recorded, unwired: a dedicated runner whose custom
  Docker network is egress-filtered at the host (nftables: `gitlab.com`
  only), which the helper would survive and the scanners could not
  exfiltrate past.
- **The split's runtime staging** (measured on the first hardened GitHub
  run, 2026-12-10): a fresh scan container carries the tool's runtime
  dependencies through the staged bin directory — the shared libraries by
  `LD_LIBRARY_PATH`, and, for the .NET-based cyclonedx-cli, the **ICU
  data file** by `ICU_DATA` (the pinned Alpine base's `icu-libs` ships
  only the ~9 KB data shim; the data is the `icu-data-en` package's
  `icudt*.dat`, which a container without `/usr/share/icu` lacks — the
  validation aborted with "Could not load ICU data. UErrorCode: 2" until
  the data file was staged beside the binary). The staging lives in the
  installers (fail-closed, a search that matches nothing fails the
  provision step); the local reproduction confirmed the libraries alone
  fail and the libraries plus the data file pass. The same first run
  measured the contract rule the split rides on: the preparations' argv
  carries repo-relative paths only (the tool container's workspace root
  differs from the preparation's — the ignorefile absolute at
  preparation time died with "ignore file not found").
- **Local fidelity**: `gitlab-ci-local` has no per-job network mode (its
  `--network` is global, and the local entry runs `--network host` for the
  loopback registry), so the local emulation runs every job **with**
  network; the isolation is proven on the platform runs, not locally. The
  `--network none` of the GitHub composite is likewise a platform
  behavior.

The excluded gates are networked by design (the vulnerability-database
download, the base-image pulls, the registry pull and push, the signature
upload, the promotion copy) — the same file records them.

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
file, `ci/common/transient-artifacts.list` (one line per identity:
`<identity> <gitlab-job> <class>`, where the identity is the GitHub upload
name where GitHub uploads it — one artifact per evidence producer since the
single-run adapter — and the GitLab artifact's label otherwise), which the
wiring suites (`pnpm test:py`) enforce entry for entry on both providers —
an artifact declaration that is classified nowhere fails the suite. On
GitHub the same two classes hold with the one-day floor as the transient
retention: the handoffs ride run-scoped artifacts (the platform's
measured refusal of the within-run cache), and the caller's
`prune-transients` job deletes the run's transients once both units
complete — the heavy database transport's residency is the run's length,
not a day:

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
through the committed gate entry (`ci/common/gates/local.py`), which fails closed
with the same messages.

**Operator action** (the same pattern as Auto-cancel): enable the project
setting **Keep artifacts from the most recent successful pipelines**
(Settings → CI/CD → General pipelines). History then prunes itself — the
retention settings above apply — while the last green pipeline's evidence
stays browsable.

### Operator actions: turning the pipeline-path governance into enforcement

The pipeline's own definition files are owner-governed (design D4 of the
pipeline-isolation change): `.github/CODEOWNERS` (the one location both
platforms read) assigns owners to both adapters' definitions, the
provider-agnostic core under `ci/common/`, and the guard and gate tests
under `ci/common/gates/tests/` — the hermetic coverage check fails closed when a
pipeline-critical path has no owner entry. The settings that turn the
ownership into enforcement live outside the repository (a commit cannot
flip them), so they are documented as operator actions, each with its
platform settings path:

- **Required owner review on the pipeline paths.** GitHub: a ruleset
  including the pipeline paths with required review
  (**Settings → Rules → Rulesets**, or branch protection
  **Settings → Branches** with a matching path rule). GitLab: protected
  branches with merge checks on the same paths
  (**Settings → Repository → Protected branches**).
- **GitLab protected runners assigned to the registry-writing jobs**
  (`docker-build`, `supply-chain-sign`, `docker-promote`): tag the trusted
  runners and assign the tags to those jobs
  (**Settings → CI/CD → Runners**). A runner-class network isolation for
  the clean scans was considered and left unwired: the runner's
  `network_mode` is global to the helper and build containers, so the
  workable shape is an egress-filtered Docker network at the runner host
  (nftables allowlist, `gitlab.com` only) — recorded as the considered
  alternative in the Network isolation section.
- **GitLab's Token Access limited to this project**
  (**Settings → CI/CD → Token Access**): project-scoped tokens only, so a
  token minted in another project cannot drive this pipeline's registry
  chains.
- **GitHub's organization-level action allowlist**, the platform-native
  complement of the repository's committed allowlist: restrict the
  actions an organization member may reference to the reviewed set
  (**Organization settings → Actions → General → Actions permissions**,
  "Allow selected actions and reusable workflows"), on top of the
  governance gate that checks every `uses:` reference against
  `ci/common/gates/action-allowlist.list`.

**Runner image caching.** The runners should keep pulled images on the node
instead of starting from a blank machine every job: in the GitLab Runner's
`config.toml`, set `pull_policy = ["if-not-present"]` (Kubernetes executors:
the equivalent `imagePullPolicy: IfNotPresent`). This is safe here precisely
because every image is digest-pinned — a `tag@sha256` reference is immutable,
so a cached copy can never be stale in a way that changes what runs (never do
this behind floating tags). The expensive non-image state is already cached
in-repo: the pnpm store, the release tarballs the installers fetch
(version-keyed, digest-verified at every run), and the Grype database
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
stay recorded in the `ci/common/wrappers/run-docker-build.sh` header, so a future change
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
`ci/common/wrappers/run-docker-promote.sh` before it exited 0.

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
`ci/cache/tarball-cache/: no matching files` warning was the symptom) and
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
  job. `docker-build` runs `ci/common/wrappers/run-docker-build.sh` in the pinned buildah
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
  preparation job. `supply-chain-sbom` runs `ci/common/wrappers/run-sbom.sh` after
  installing Syft, and the wrapper guards the digest contract fail-closed
  (`IMAGE_DIGEST` a sha256 identity, the registry variables present) and
  composes the catalogue argv itself. The catalogue the job produces is
  validated by the VEX preparation (it must name the recorded digest).
- `supply-chain-vex-prepare` validates the catalogue the sbom job produced
  (it must name the recorded digest), the grype-db prefetch's published
  contract (`reports/grype-db-ok.env` — the verified-database attestation),
  the committed `vex/openvex.json` and the shared blocking severities, and
  composes the matcher argv with the image blocking verdict embedded;
  `supply-chain-vex` runs `ci/common/wrappers/run-vex.sh` on the pinned Alpine base (Grype
  installed at job start from its committed-digest-verified release): one invocation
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
  audit job. `docker-promote` runs `ci/common/wrappers/run-docker-promote.sh` in the pinned
  Alpine base (regctl, the release-pinned binary, installed at job start by
  `ci/common/tools/install-regctl.sh`) and audits the complete evidence set in-job, before the copy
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
  the preparations compute the diff base into the argv
  (`ci/common/wrappers` consume `BASELINE_COMMIT: $CI_MERGE_REQUEST_DIFF_BASE_SHA`
  declared on the preparation jobs) and the two
  execution jobs (`secrets`, `sast`) fetch the **full history**
  (`GIT_DEPTH: "0"`; the GitHub twin's `fetch-depth: "0"`) — measured
  2026-12-10: the runner's shallow default (depth 50) cut a long-lived
  branch's diff base out of the object store and the scan died naming the
  missing sha. A pipeline without a diff base scans everything
  (full history for secrets, whole tree for analysis), and an all-zero
  value is treated as no baseline. Locally the hooks resolve the same
  variable through `ci/common/wrappers/baseline-commit.sh`:
  `BASELINE_COMMIT="$(ci/common/wrappers/baseline-commit.sh)" python3 ci/common/gates/local.py secrets` /
  `python3 ci/common/gates/local.py sast`.
- `sca-prepare` / `iac-prepare` validate their inputs and the shared
  blocking severities (the SCA preparation also validates the grype-db
  contract the prefetch publishes) and compute the complete tool argv;
  `sca` runs `ci/common/wrappers/run-sca.sh`:
  a Grype scan of the repository source — the dependency graph declared by
  the committed lockfile and manifest (`pnpm-lock.yaml`,
  `requirements.txt`, with `package.json` added through
  `SYFT_SELECT_CATALOGERS`) — one invocation carrying both the blocking
  verdict (`--fail-on`, measured exit 2 on a finding at or above the
  threshold) and the evidence (`-o json=reports/grype-sca.json`,
  `-o sarif=reports/grype-sca.sarif`). `iac` runs `ci/common/wrappers/run-iac.sh`: a Trivy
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
- `grype-db` prefetches the Grype vulnerability database into `ci/cache/grypedb/`
  (`ci/common/wrappers/grype-db.sh`: a stamp beside the database marks the last download;
  older or missing — beyond the 24-hour window — means download), shared
  with the `sca` and `supply-chain-vex` jobs through the `grype-db` cache
  (pulled only, never pushed by a gate). Having verified the database it
  produced, the prefetch also publishes the dotenv contract
  `reports/grype-db-ok.env` (`GRYPE_DB_OK=true`) — classified transient
  (`- grype-db transient` in `ci/common/transient-artifacts.list`), expiring one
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
  (`PYTHONPATH=ci/common python3 -m gates.check_digests`, on `PYTHON_IMAGE`) over
  the pinned image file and the
  Dockerfile base images: a bare tag fails the pipeline.
- The pipeline's own `image:` lines must be `tag@sha256` or a `$VAR`; a
  repository-owned Semgrep rule (`ci/common/semgrep/pipeline-images.yml`, added as a
  second config to the SAST gate) fails the scan on a bare or floating tag.
- The supply-chain evidence (`ci/common/wrappers/run-sbom.sh`, `ci/common/wrappers/run-vex.sh` and
  `ci/common/wrappers/run-sign.sh` in three sequential jobs —
  `supply-chain-sbom`, `supply-chain-vex`, `supply-chain-sign`, chained with
  `needs:`, hermetically tested under `pnpm test:py`; the CBOM chain joins
  it as the fourth pass: `ci/common/wrappers/run-cbom-repo.sh`, `ci/common/wrappers/run-cbom-image.sh` and
  `ci/common/wrappers/run-cbom-merge.sh` in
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
    committed-digest-verified release; the binary is caxa-packaged and its embedded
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
    start from its committed-digest-verified release), chained with `needs:`:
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
  at job start from a committed-digest-verified GitHub release: the Syft, Grype,
  Cosign, cdxgen `cbom` and cyclonedx-cli versions live in
  `ci/common/tools/tool-versions.list` (`SYFT_VERSION`, `GRYPE_VERSION`, `COSIGN_VERSION`,
  `CDXGEN_CBOM_VERSION`, `CYCLONEDX_CLI_VERSION`) and are installed by
  `ci/common/tools/install-syft.sh`, `ci/common/tools/install-grype.sh`, `ci/common/tools/install-cosign.sh`,
  `ci/common/tools/install-cbom.sh` and `ci/common/tools/install-cyclonedx-cli.sh`
  —
  alongside Trivy (the pinned `TRIVY_IMAGE` serving the `iac` job), the
  CBOMkit-theia image (the pinned `CBOMKIT_THEIA_IMAGE` serving the
  `cbom-image` job) and buildah
  (the `docker-build` job). The promotion is image-less too: its tool is the
  release-pinned regctl binary (`REGCTL_VERSION` +
  `REGCTL_SHA256` in `ci/common/tools/tool-versions.list`, installed by
  `ci/common/tools/install-regctl.sh` into the same pinned Alpine base).
  Every release-asset tool is pinned the same way — version **plus** the
  committed sha256 digest of its release asset
  (`SYFT_SHA256`, `GRYPE_SHA256`, `COSIGN_SHA256`, `CDXGEN_CBOM_SHA256`,
  `CYCLONEDX_CLI_SHA256`, `REGCTL_SHA256`), verified in-repo by
  `committed_release_asset` in `ci/common/tools/lib.sh` before anything is
  installed. The release asset is taken from the project cache when the job
  restored it (one version-keyed cache entry per tool — a version bump
  changes the key), but the cached bytes are verified against the committed
  digest exactly like a fresh download: a failed download or a mismatch
  fails closed naming the tool, and a missing digest entry never downgrades
  to anything fetched at runtime. The cache only removes a re-download,
  never a verification.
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
  it, so they never install Node dependencies. The `governance` job joins
  them (the check-stage twin on both adapters, the pinned Python image).
