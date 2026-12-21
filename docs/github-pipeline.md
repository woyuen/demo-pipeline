# The GitHub adapter

## CI pipeline (GitHub Actions)

`.github/workflows/ci.yml` (the caller), `.github/workflows/analysis.yml`
and `.github/workflows/supply-chain.yml` (the two reusable clusters) are
the second provider adapter: the same provider-agnostic machinery (the
`ci/common/gates/` preparations, the `ci/common/wrappers/run-*.sh` execution wrappers, the pinned
images in `ci/common/tools/tool-images.env`, the pnpm scripts) scheduled by GitHub
Actions as **one run per push**. A workflow file is a hard run boundary on
GitHub — mirroring the GitLab file organization produced four independent
runs per push, with seven in-run twins compensating for the boundary. The
`workflow_call` composition removes it: the caller declares the only
push and pull_request triggers, calls the two clusters, and hosts the
promotion as a caller-level job needing both units.

The run at a glance — one composition, two clusters, the two caller-level
jobs that need both (the caller's two unit edges stand in for the
cross-cluster dependency edges the wiring suite cannot express directly):

```mermaid
flowchart TD
    PUSH["push to main, or any pull_request"] --> CI["ci.yml - the caller: the only trigger surface"]
    CI --> AN["analysis.yml - lint, secrets pair, check-digests, governance, iac pair, build, test, gate-logic, sast pair"]
    CI --> SC["supply-chain.yml - grype-db, docker-build, sca pair, CBOM chain, SBOM catalogue, VEX chain, signing chain"]
    AN --> PROMOTE["docker-promote - caller-level job: audits the evidence set, publishes the commit-SHA tag"]
    SC --> PROMOTE
    AN --> PRUNE["prune-transients - caller-level job, green runs only: deletes the run's transient artifacts"]
    SC --> PRUNE
```

- **The cluster cut (design D1).** The clusters are cut where the
  dependency graph has no edges:
  - `analysis.yml` — every job that consumes neither the staged image
    digest nor the vulnerability database: `lint`, the secrets pair
    (`secrets-prepare` → `secrets`), `check-digests`, `governance` (the
    governance gate's twin of the GitLab check-stage job), the iac pair,
    the production `build` and `test`, `gate-logic`, the sast pair. Starts
    at run start.
  - `supply-chain.yml` — every consumer of the digest and/or the
    database: the run's single `grype-db` prefetch, `docker-build`, the
    sca pair (`sca-prepare` → `sca`), the CBOM chain (`cbom-repo`,
    `cbom-image`, `cbom-merge-prepare` → `cbom-merge`), the SBOM
    catalogue (`supply-chain-sbom`), the VEX chain
    (`supply-chain-vex-prepare` → `supply-chain-vex`) and the signing
    chain (`supply-chain-sign-prepare` → `supply-chain-sign`). Starts at
    run start — the image is staged while the analysis gates still run.
  - `docker-promote` is the caller's own job: it needs both workflow
    units, downloads the wrapper's complete audited evidence set by name
    from the same run into `reports/`, and runs the committed audit
    wrapper unchanged.
    Zero twins: every job is declared once and runs once per run.
- **Job-for-job parity on the union (design D2).** The wiring suite
  (`ci/common/gates/tests/test_github_adapter_wiring.py`, hermetic, run by
  `pnpm test:py`) asserts that the union of the two cluster files' jobs —
  plus the caller's promotion — is job-for-job the union of the four
  GitLab stage templates: the same names, the identical commands (each
  job's chained script or run step, split on the `&&` joins), and the
  same dependency edges (the caller's two unit edges stand in for the
  cross-stage ones). No gate flag, severity threshold, or exit-code
  mapping is written inline; the suite's deliberately non-conforming
  samples (a template job missing from the union or declared twice, an
  inline tool flag, a bare-tag image, a permission outside the
  exceptions, a handoff uploaded as an artifact or keyed without the run
  identity, a promotion download left out, a composite carrying gate
  policy) fail it.
- **Repeated steps are local composites (design D3).** Four composites
  under `.github/actions/` factor the measured step patterns:
  `node-setup` (checkout, the pinned pnpm store cache keyed on the
  committed lockfile — the key computed in the workflow, hashFiles being
  unavailable in composite steps — and the frozen install), `image-run`
  (the runtime-invocation shape: the entrypoint cleared so the committed
  wrapper runs in the image's shell, the workspace mounted read-only, the
  writable directories pre-created runner-owned and mounted read-write
  over it, the environment passed by name — parameterized by the image,
  the env list, the mounts and the chained script; the `network` input is
  the isolated scans' `--network none`), `publish` (one named
  evidence upload) and `fetch` (the by-name evidence download). Each
  composite is policy-free; a local composite is referenced by its
  in-repo path and reviewed with the commit that changes it — the
  documented exception to SHA-pinning external actions (a
  repository-local file carries no external reference to pin; the same
  tracking-pin class as the PyYAML apk package). The four external
  actions keep their full-SHA pins.
- **Handoffs ride run-scoped artifacts; the platform refuses the
  within-run cache (design D5, amended by the measurement).** Measured
  twice — the runs of 2026-12-04 (the former build workflow's comment)
  and this change's first run (every handoff restore missed:
  `load-contract` named the missing contract, the sca preparation named
  the missing `grype-db-ok`) — the platform's cache service carries a
  saved entry only to the **next** run; a job-to-job same-run handoff is
  what `upload`/`download-artifact` exist for. Every job-boundary
  carrier that is not proof — the gate contracts (the preparation
  dotenvs), the CBOM transport bundle, and the vulnerability-database
  transport with its `GRYPE_DB_OK` verification contract — therefore
  travels as a run-scoped artifact declared with `retention-days: 1`,
  the platform's retention floor and the transients' residency bound:
  the producer uploads (a failed producer uploads nothing and its
  consumers never run — `needs:`), the consumers download by name into
  the same `reports/` layout, and a failed download fails closed through
  the consuming preparation's own contract validation, naming the
  missing handoff. The storage-quota relief rests on the single-run
  restructure itself: one run instead of four, one prefetch instead of
  three, evidence one artifact per producer — and the caller's
  `prune-transients` job deletes the run's transients on a green
  conclusion, so the heavy database transport's residency is the run's
  length (on a failed run the handoffs stay for the one-day retention,
  keeping partial re-runs possible). GitLab
  needs no counterpart: its heavy transport already rides the runner
  cache, its contracts expire in one hour by themselves, and its
  evidence is measured small (the runs of 2026-12-10: ~5 MB per
  pipeline).
- **Token and triggers.** The workflow-level permission default is the empty
  map (`permissions: {}`) — nothing is inherited: every job and call
  declares its exact grant from the committed grants map
  (`ci/common/gates/job-grants.map`), and the two registries of the
  posture — that grants map and the action allowlist
  (`ci/common/gates/action-allowlist.list`, every external action pinned by
  full commit SHA: `actions/checkout` v7
  (`persist-credentials: false`), `actions/upload-artifact` v7,
  `actions/download-artifact` v8, `actions/cache` v6 (bumped from v4 after
  the first run: v4 targets Node 20, which the runner deprecates; v6.1.0
  targets Node 24 natively)) — are enforced by the governance gate
  (`ci/common/gates/adapter_governance.py`), a check-stage job on both
  adapters and a pre-commit hook entry (`ci/common/gates/local.py
  governance`). Triggers are `push` (filtered to the default branch) and
  `pull_request` on the caller only, `pull_request_target` never used, and
  no repository secret is referenced — a fork's pull request runs the
  checks unprivileged, and its read-only token fails the ghcr.io pushes
  closed (the documented fork-safety consequence: a red `docker-build`
  job on the fork, the digest and signing chains never start, the
  promotion never runs, while the analysis cluster still runs and
  publishes its evidence). The posture is unchanged by the
  restrict-fork-mr-pipelines change (2026-12-21), because the cost model
  differs per provider: a public repository's standard-runner minutes
  carry no quota, so a fork's pull request spends nothing — the GitLab
  twin restricts its merge-request pipelines to same-project change
  requests (the ~400 shared-runner minutes belong to the trunk), and the
  asymmetry is the recorded decision. The operator abuse guard is
  **Require approval for first-time contributors** (Settings → Actions →
  General → Actions permissions): a first contribution from a new author
  runs only after approval, which bounds the flood without touching the
  posture. The trigger policy is one pipeline per commit
  state (the GitLab section's tradeoffs apply symmetrically: a branch push
  without an open pull request starts no pipeline; a `pull_request` run
  promotes under the merge-commit SHA the event carries). The runner is
  pinned (`runs-on: ubuntu-24.04`).
- **Failure propagation: a documented platform difference.** When a
  blocking gate fails, GitHub skips the jobs that depend on it
  (`needs`): the promotion never runs — a failed run publishes no image.
  But the platform has no run-wide fail-fast: `concurrency` cancels only
  superseded runs and the matrix `fail-fast` only matrix siblings, so the
  **independent** jobs of the failed run keep going to conclusion until
  the caller's units conclude and the promotion skips. GitLab's twin is
  the committed `workflow: auto_cancel: on_job_failure: all` (a failing
  job stops the whole pipeline immediately); the GitHub residual — a
  condemned run's independent jobs burning to the end — is recorded here
  as the platform difference, with the canceler-job pattern (poll the
  run's jobs, cancel on first failure) as the considered alternative and
  its cost (a runner billed for the run's length, `actions: write` on the
  watcher) as the reason it stays unwired.
- **Every job runs in its pinned image.** Every image reference in the
  clusters is the literal digest-pinned reference of `ci/common/tools/tool-images.env`
  — GitHub rejects the `env` context in `container.image` (measured at
  the first push, 2026-12-03), so the workflows carry no `env:` image
  block and the wiring suite enforces the single-source parity
  entry-for-entry, including the `image-run` composite's image input. The
  composites carry no image of their own: the literal arrives as the
  input, still the identical pinned entry. Where the runner can host the
  image, the job is a `container:` job (the Node, Python and Trivy
  images, and the theia image), clearing the entrypoint of the
  tool-entrypoint images (Trivy, theia — the twin of GitLab's
  `entrypoint: [""]`). Where it cannot — measured on the first runs: the
  pinned Alpine base is musl and ships no bash (`grype-db`, `sca`,
  `cbom-repo`, `cbom-merge`, `supply-chain-sbom`, `supply-chain-vex`,
  `supply-chain-sign`, `docker-promote` — the ones running on Alpine),
  the Kingfisher image's container user cannot write the runner's
  file-commands directory (`secrets`), the Semgrep image is musl without
  bash (`sast`), and the pinned buildah image's user-namespace setup is
  refused inside the job container (`docker-build`, measured at the first
  real run, 2026-12-08:
  `unshare(CLONE_NEWUSER): Operation not permitted`) — the job runs on
  the GitHub-hosted runner and invokes the same digest-pinned image
  through the container runtime, with the image's entrypoint cleared, in
  one invocation that chains the committed scripts, with the workspace
  mounted read-only and only the directories the job must write mounted
  read-write over it: the scanner never writes into the project. Three
  measured accommodations make the writes work: the writable directories
  are pre-created runner-owned (a cache-restore miss leaves no directory,
  and docker would create the mount point root-owned, unwritable by the
  runner uid), the report directory is opened for the image's own uid
  (`chmod 0777 reports` — Kingfisher's `app` user writes the SARIF), and
  the grype containers run as the runner's own uid with grype installed
  through a writable bin mount (grype creates its database directory
  700-root, which the cache save's tar cannot read otherwise). The
  buildah container's measured accommodation is different in kind: the
  runner's Docker confinement refuses the user-namespace setup buildah
  needs even in a plain `docker run` — measured locally on the same
  daemon, `--security-opt seccomp=unconfined` alone is still refused; the
  pair with `--security-opt apparmor=unconfined` lets the build through,
  and the real run of 2026-12-08 froze the pair. The `sast` job
  additionally passes the PyYAML tracking pin into the container by name
  (`PYYAML_VERSION`, the same tracking pin the GitLab template carries: a
  package is not an image and carries no digest), and the two diff-scoped
  tool jobs (`secrets`, `sast`) check out the full history
  (`fetch-depth: 0`): measured on the runs of 2026-12-04, the default
  shallow checkout lacks the pull request's base commit object, which the
  tools' own baseline handling (semgrep's `--baseline-commit`,
  kingfisher's `--since-commit`) resolves through git inside the
  container.
- **Contracts travel as data.** GitLab injects a preparation's dotenv
  report natively; GitHub has no equivalent. The preparation's contract
  arrives as the run's cache handoff, the consuming gate job restores it
  by the exact run key, and the committed loader (`.github/scripts/load-contract.sh`)
  appends its single-line `KEY=VALUE` lines to `$GITHUB_ENV` verbatim —
  never sourced, failing closed naming the missing file or the offending
  line, and carrying no gate policy of its own.
- **The prefetch and its handoff.** The single `grype-db` job (in the
  supply-chain cluster, needed by the SCA and VEX chains exactly as the
  GitLab `needs:` graph declares) downloads the database once per
  24-hour window: it restores the shared `grype-db` cache entry (the
  prefix fallback is the shared window's own semantics — a stale entry is
  refreshed by the committed script) and saves it back, so a fresh entry
  is a restore-plus-early-exit. The database it produced — with the
  `GRYPE_DB_OK` contract the script writes beside the same verification —
  travels to this run's consumers as two run-scoped artifacts
  (`grype-db`, published with `include-hidden-files` because the stamp is
  hidden, and `grype-db-ok`), downloaded by name; the preparations
  validate the contract, the execution jobs consume the database. A
  prefetch that produced no database fails the job and publishes no
  contract. With one prefetch per run the four-workflows' twin race is
  gone by construction (the runs of 2026-12-04 measured the two twins
  racing the shared key's reservation — the loser's save is a warning
  that leaves no entry — and the same measurement is what rules the cache
  out as the same-run handoff). The prefetch wrapper's third measured
  fact stands: **a stamp is not a database** — a cache directory holding
  the stamp alone is treated as holding no database, and the download
  runs.
- **The supply-chain chain and the promotion.** `docker-build` (in the
  supply-chain cluster, starting at run start) pushes `:staging` to ghcr.io
  with the per-job workflow token — the GitHub twin of GitLab's ephemeral
  `CI_REGISTRY_USER`/`CI_REGISTRY_PASSWORD` pair, minted for the job and
  revoked at job end, never stored (measured 2026-12-08: build, login and
  push all succeed with it) — and records the registry-retained digest.
  The digest evidence (`reports/image-digest.txt` and the dotenv contract
  `reports/image.env`) is published even on failure as the one
  `image-digest` artifact, loaded as data by `.github/scripts/load-contract.sh` into
  every image-consuming job. The CBOM, SBOM, matcher and signing
  documents upload under one artifact per producer with `if: always()` —
  a failing gate keeps its evidence (measured live: the matcher's
  blocking exit still published its reports) — and the caller's
  `docker-promote` downloads the wrapper's complete audited evidence set
  by name into `reports/` before the audit runs. The promotion runs in
  the pinned Alpine base through the runtime fallback (`ci/common/tools/install-regctl.sh`
  and `ci/common/wrappers/run-docker-promote.sh` chained in one invocation, the workspace
  read-only, only `reports/` and the tarball cache mounted read-write
  over it) and publishes the pushed digest either way. Measured on the
  first real run (2026-12-09, push event, every job green): theia hosted
  its container form; the same-run ghcr pull worked with the sibling
  jobs' `packages: read` token (no one-time package setting); Cosign's
  four attestation pushes and the digest signature succeeded with the
  per-job workflow token; and the promotion's copy published the
  commit-SHA tag with the retained digest matching the staged one.
- **Evidence uploads: one artifact per producer (design D4).** The
  uploads are exactly the run's proof: `image-digest` (the digest pair),
  `kingfisher-sarif`, `semgrep-sarif`, `trivy-iac-sarif`, `grype-sca`
  (the SCA report pair), `cbom-repo`, `cbom-image`, `cbom-merged` (the
  validated document, published once by the merge execution — the
  GitHub-only re-upload under a second name is gone, matching the GitLab
  shape), `sbom` (the three-document set), `matcher` (the matcher's four
  reports), `cosign-pub`, `cosign-bundles` (the five attestation bundles — the four documents and the self-signed key)
  and `pushed-image` (the pushed digest pair). No upload declares a
  retention override, and the classification
  (`ci/common/transient-artifacts.list`) is enforced entry for entry by the
  wiring suite: the handoffs declare the one-day floor
  (`secrets-contract`, `iac-contract`, `sast-contract`, `sca-contract`,
  `cbom-transport`, `cbom-contract`, `vex-contract`, `sign-contract`,
  `grype-db`, `grype-db-ok`), the evidence keeps the platform default.
  The caller's `prune-transients` job deletes the run's transients on a
  green conclusion (its step carries `continue-on-error` so a fork's
  read-only token never fails the run); on a failed run the prune is
  skipped — the handoffs stay for the one-day retention, so a partial
  re-run ("Re-run failed jobs") still finds its producers' artifacts —
  which is what bounds the heavy database transport's residency on the
  common (green) path to the run's length.

### The verification key in the registry

The signing job's public key (`reports/cosign.pub`) is published only as a
CI artifact by default — and CI artifacts expire (the sections above). The
registry's signature and attestations are verifiable only with that key,
so the promotion — the pipeline's only publisher — moves it to the durable
place before anything is published (prune-transient-artifacts, design D4,
amended 2026-12-10 after the registry measurements below):

- **A tag naming the digest.** The key is pushed under
  `sha256-<staged digest>.cosign-pub` in the same repository — the tag
  scheme, not the referrers route. Measured twice on the GitLab Container
  Registry (2026-12-10): the registry validates **every media type in a
  manifest against its own allowlist** and rejected the artifact with the
  custom type — first as the layer's label, then as the manifest's
  `artifactType` field (the falco, flux and fleet issues are the same
  rejection class) — while cosign's own attestations, whose types are
  allowlisted, push green on the same registry. The key artifact
  therefore carries only standard media types (the empty config, the OCI
  tar layer) and declares **no artifactType at all**; the identity is the
  tag, which embeds the digest the key binds to.
- **The fresh-output check.** The promotion then reads the artifact back:
  the manifest's raw body (the layer digest extracted), then the blob
  itself, compared byte for byte with the audited key; a failed push, a
  missing manifest, a failed blob read, or differing bytes exit non-zero
  **before the copy** — no `<commit SHA>` tag is ever published without
  its verification key in the registry. A consumer cross-checks the same
  way: the signature verifies with the key fetched from the tag, and a
  swapped key fails the verification against the run's CI evidence.
- **Retrieval after the CI artifacts expire.** A third party verifies the
  registry's signature and attestations with registry credentials alone:

  ```sh
  regctl manifest get "ghcr.io/woyuen/demo-pipeline:sha256-<promoted digest>.cosign-pub" --format raw-body
  regctl blob get "ghcr.io/woyuen/demo-pipeline" sha256:<layer digest from the manifest>
  ```

  The publication lives in the provider-agnostic `ci/common/wrappers/run-docker-promote.sh`,
  so both registries (the GitLab Container Registry and ghcr.io) hold the
  key artifact linked to their promoted digest.
