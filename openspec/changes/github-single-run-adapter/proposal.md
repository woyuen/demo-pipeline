# Proposal

## Why

Each push to GitHub currently starts **four independent workflow runs**
(check, build, package, secure), and the secure workflow — which needs the
complete evidence set inside one run to audit the promotion — **recopies
seven producer jobs as in-run twins**: the image is built twice, the four
analysis gates scan twice, the Grype database is prefetched three times,
evidence is stored in duplicate, and the cleanup workflow fires four
times. The root cause is structural: GitLab's stage files are merged into
one pipeline by `include:`, but a GitHub workflow file is its own run
boundary, so mirroring the GitLab file organization produced four runs
where GitLab has one. GitHub's `workflow_call` is the missing include: a
caller can compose reusable workflows into a **single run**, which removes
the artifact boundary that the twins exist to compensate for. With `act`
retired (its limitations shaped the current structure, and the user has
decided the real pipeline takes precedence), nothing blocks that move.

## What Changes

- **One run per push.** A caller workflow `ci.yml` (`on: push,
  pull_request`) composes the adapter; the four stage-mirror workflows are
  replaced by **two reusable cluster workflows**, cut where the dependency
  graph has no edges:
  - `analysis.yml` — everything that consumes neither the staged digest
    nor the vulnerability database: `lint`, the secrets pair,
    `check-digests`, the iac pair, `build`, `test`, `gate-logic`, the
    sast pair. Starts at run start.
  - `supply-chain.yml` — everything that consumes the digest and/or the
    database: the single `grype-db` prefetch, `docker-build`, the sca
    pair, `cbom-repo`, `cbom-image`, the CBOM merge chain, the SBOM
    catalogue, the VEX chain, the signing chain. Starts at run start —
    the image is staged while the analysis gates still run (the overlap
    the duration-optimization change won is preserved).
  - **`docker-promote` becomes a caller-level job** needing both
    clusters, downloading the complete evidence set by name from the same
    run — the committed audit wrapper unchanged.
  - **Zero twins**: every job is declared once and runs once; grype-db is
    prefetched once per run; nothing is gated on a whole workflow it does
    not need (the previous cluster-cut variants' residuals — the grype-db
    twin and the cbom-repo delay — do not exist in this cut).
- **The GitHub parity contract becomes behavioral.** Job-for-job parity
  with the four GitLab stage templates is enforced by the wiring suite on
  the **union of the two cluster files** — same job names, same commands,
  same dependency edges (transitive through the caller's two workflow
  edges) — instead of one-file-per-stage mirroring. The twin-parity
  machinery (97 references in the wiring suite) is deleted because the
  twins are gone.
- **Repeated steps become local composite actions.** The docker-run
  invocation pattern (entrypoint cleared, read-only workspace mount,
  writable mounts, env passed by name — ~15 lines × ~10 jobs), the Node
  setup (checkout + store cache + the pinned pnpm bootstrap), the evidence
  publication (`if: always()` + retention class) and the by-name
  downloads factor into parameterized composites under `.github/actions/`
  — cutting the measured 45 upload + 57 download steps roughly in half.
  Each composite carries no gate flag, threshold, or exit-code mapping.
- **One artifact per producer.** Multi-file producers publish one named
  artifact (digest pair, SBOM set, matcher reports, cosign bundles,
  pushed-image pair) instead of one upload per file; consumers download
  by name into `reports/` with the same file layout — the promotion's
  file-based audit unchanged.
- **The CBOM is published once.** The merge job's validated document is
  consumed directly (`cbom-merged`, reclassified evidence); the GitHub
  re-upload under a second name (`cbom-validated`) is gone — matching the
  GitLab shape.
- **The GitHub side of the two prior de-greasing items lands here.** The
  preparations in the new shape validate the prefetch's `GRYPE_DB_OK`
  contract (instead of downloading the database for an emptiness check),
  and the sast job gains the rule-set cache step keyed on the pin file.
- **`act` is removed.** `ci/local-github.sh` (201 lines, most of it
  accommodations for act's JavaScript-action and container limitations),
  its test suite, the `pnpm ci:local:gh` script, the mise pin, the
  `ACT_RUNNER_IMAGE`/`ACT_NODE_IMAGE` entries in `ci/tool-images.env`,
  and the README's act sections all leave. The GitLab local emulation
  (`gitlab-ci-local`, which runs the same committed wrappers) stays and
  remains the structural proof.
- **The cleanup prunes one run.** `cleanup.yml` triggers on the single
  caller workflow's completion — one cleanup run per push instead of
  four.

No new security tool is introduced; every tool keeps producing exactly the
artifacts it produces today. The measured platform facts embedded in the
current workflows (the runtime-fallback hosting forms, the uid/mount
accommodations, the security options on the buildah invocation, the
fork-safety consequences) are carried over unchanged into the new files.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: the four "GitHub *X* workflow mirrors the GitLab *X*
  stage" requirements and "The secure workflow redeclares its cross-stage
  producers in-run" are **removed**, replaced by requirements stating the
  single-run composition and the cluster cut, with parity enforced on the
  union; the per-workflow prefetch requirement is renamed and restated for
  the single in-run prefetch; "Every job runs in its pinned image" accepts
  the image literal arriving as a composite input (still the identical
  pinned entry, still enforced); the wiring-suite requirement states the
  union parity and the composite coverage; the local-emulation
  requirements narrow to the GitLab emulator; the cleanup requirement
  triggers on the one workflow; the transient-classification requirement
  reflects the single CBOM publication.

## Impact

- **GitHub adapter**: `.github/workflows/` — `ci.yml` (new caller),
  `analysis.yml` and `supply-chain.yml` (new reusable clusters),
  `check.yml`/`build.yml`/`package.yml`/`secure.yml` (deleted),
  `cleanup.yml` (trigger narrowed); `.github/actions/` — new composites
  (`node-setup`, `image-run`, `publish`, `fetch`).
- **Wiring suite**: `test/gates/test_github_adapter_wiring.py` rewritten
  (union parity, composite coverage, twin machinery deleted);
  `ci/transient-artifacts.list` reclassified (one identity per producer,
  `cbom-merged` evidence, the `grype-db-ok` line flips to two providers).
- **Local emulation**: `ci/local-github.sh`, `test/gates/test_local_github.py`,
  `pnpm ci:local:gh`, the mise act pin, `ACT_*` image entries — removed.
- **Documentation**: README's GitHub sections rewritten (one run, the
  cluster cut, the composites, the least-privilege frame, the refresh
  procedure's "five places" note, the act sections removed).
- **Provider-agnostic surface**: `ci/gates/`, `ci/run-*.sh`, `ci/lib.sh`
  unchanged — the clusters call the identical committed commands the
  GitLab templates call.
- **Out of scope**: the GitLab adapter (already single-pipeline; only the
  shared classification file and wiring assertions it consumes change);
  any gate policy, blocking severity, threshold, evidence format, or
  wrapper behavior; the deferred README editorial slimming beyond the
  sections this change rewrites. No public API route changes — nothing
  BREAKING.
