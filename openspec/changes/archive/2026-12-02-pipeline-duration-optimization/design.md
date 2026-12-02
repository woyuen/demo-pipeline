# Design

## Context

The single-scanner pipeline measured 6 min 05 s on GitLab (README). The
critical path is ten serial jobs
(`docker-build-prepare → docker-build → sbom-prepare → sbom → vex-prepare →
vex → sign-prepare → sign → promote-audit → promote`); the tool work itself
is negligible (measured on the pinned tools: Syft catalogue of the distroless
base 4 s, Grype matcher over the prefetched database 2–4 s). The time lives
in transfers and job starts: `ci/run-docker-build.sh` runs `pnpm ci` inside
buildah against a fully cold store on every pipeline (~21–26 s measured
locally, colder in CI, plus base-image pulls), the buildah storage is
ephemeral so no layer is ever reused across pipelines, `ci/run-docker-promote.sh`
pulls the staged image into storage and pushes it back out (two full
transfers), and every supply-chain job re-downloads its release tarball
from GitHub before verifying it.

The user decided on 2026-12-02: pursue the registry-to-registry promotion
copy (C), the installer tarball cache (D) and the runner pull-policy
verification (E); reject merging the non-trivial supply-chain job pairs
(B) — one tool job per tool is kept. The first GitLab run of this change
(caches empty) measured **8 min 53 s**: the first run pays the cache-fill
cost, and the warm run is the comparable figure. In a second measure the
same day the user revised the B rejection for the three trivial
critical-path pairs (build, SBOM catalogue, promotion), keeping the
official tool images — measured on the pinned images: `BUILDAH_IMAGE`,
`SKOPEO_IMAGE` and `ALPINE_IMAGE` ship no `python3`, so the merged
validations are POSIX shell, fail-closed, tested hermetically under pytest
(design D5) — and removed the build-layer cache (design D1): the cold
build sits under the 3-minute line the decision table draws, while the
persisted-storage fill and save cost more than the warm run saved.

## Goals / Non-Goals

Goals: cut the critical path without touching any gate, verdict, validation
or fail-closed behavior; every cache introduced is either integrity-verified
at every use or branch-isolated against untrusted writes.

Non-Goals: merging the supply-chain job pairs; any change to the scans, the
severity thresholds, the contract-driven preparation model, or the
registry flow's guarantees (staging tag, digest handoff, promotion
verification); runner automation beyond the documented `pull_policy`.

## Decisions

### D1. The build cache is removed: the build stays cold and ephemeral (revised user decision, second measure)

The original scope persisted the buildah storage root in a branch-scoped,
content-keyed project cache. The measurements reversed that: the cold
build of this `Dockerfile` is **75 s** locally and ~2–3 minutes in CI —
under the 3-minute line the build-cache decision table draws — while the
persisted storage (a ~1.6 GB vfs graphroot) cost more to fill, restore and
save (upload) than the warm run saved, and the first cold GitLab run of
this change already measured the cost end to end (8 min 53 s). The
measured layer-reuse facts that motivated the experiment stay recorded
below, so a future change can re-open the question with the same
instruments:

- Layer reuse across processes requires `--layers` (`BUILDAH_LAYERS=true`)
  on the pinned buildah (v1.41.5, vfs, chroot isolation); without it every
  `RUN` re-executes even with a persisted graphroot. With it: cold 75 s →
  warm 20 s, no dependency re-download.
- A changed input re-executes only the changed steps.
- A buildah login with a storage-conf-scoped graphroot writes no
  credential into it (the authfile lands in the ephemeral runroot).
- The storage configuration path must be **absolute**: buildah's build
  subprocesses cannot resolve a relative one (measured — the copier
  subprocess stat'ed the relative path from its own working directory and
  every build fell back cold).

With the cache gone, the wrapper keeps only the fail-closed guards of the
merged trivial pair (design D5): the job builds cold into its ephemeral
default storage (`STORAGE_DRIVER=vfs`, chroot isolation — no extra runner
capabilities) and pushes exactly as before; `--layers` is removed with the
persistence it served. The documented option if the build ever outgrows
the line: `fuse-overlayfs` is shipped in the pinned `BUILDAH_IMAGE` and
often halves build time, but it requires a privileged runner (measured:
`/dev/fuse` and user namespaces are refused in the current unprivileged
job) — an operator decision, not an adapter change.

### D2. The promotion copies by digest with skopeo

`ci/run-docker-promote.sh` is rewritten around `skopeo copy
docker://<image path>@sha256:$IMAGE_DIGEST docker://<image path>:<commit
SHA>` — one registry-to-registry stream instead of buildah pull-into-storage
+ push-out. The source is addressed **by digest** exactly as the pull was,
so a concurrently moved staging tag cannot change what is promoted. After
the copy, the script re-reads the digest the registry retains for the
promoted tag (the same `Docker-Content-Digest` check the buildah promotion
ran, now through `skopeo inspect`) and fails closed naming both digests on a
mismatch. Credentials reach skopeo the way they reach every tool: per-job
environment variables (`SKOPEO_USERNAME`/`SKOPEO_PASSWORD`, or
`--registry-auth` through the documented env pair), never arguments, never
the contract. The job moves from `$BUILDAH_IMAGE` to a digest-pinned
`SKOPEO_IMAGE` (`quay.io/skopeo/stable`) declared once in
`ci/tool-images.env` and the root `variables:` block, required by the
digest guard (test first). `BUILDAH_IMAGE` keeps serving `docker-build`.

The staging push is left on buildah: it is a build-side operation (the
pusher must hold the built manifest in local storage anyway), and changing
both hops doubles the review surface for a smaller gain.

Measured expectation: the promotion drops from two transfers to one
(~30–60 s saved). Verified on the first GitLab run.

### D3. Installer tarballs come from the project cache, checksums never do

The three `ci/install-*.sh` scripts currently `wget` the release tarball and
the checksums file from GitHub on every run. The change adds a shared helper
in `ci/lib.sh`: the tarball is looked up in the project cache under a
key/prefix scoped to the tool and its version (`SYFT_VERSION` etc. — a
version bump changes the key), and on miss it is downloaded and stored. The
**checksums file is always fetched fresh** — never cached — and the tarball
(cached or downloaded) is verified against it before extraction, exactly as
today; a failed checksum fetch or a mismatch fails closed naming the tool.
Integrity is therefore proven at every run regardless of where the bytes
came from; the cache only removes a re-download, never a verification.

### D4. The runner pull policy is verified documentation, not code

The README already documents `pull_policy = ["if-not-present"]` for the
runners, safe because every image is digest-pinned (an immutable
`tag@sha256` can never be stale in a way that changes what runs). The
change verifies the section is current with the skopeo addition and records
the measured wall-clock effect; applying the setting remains an operator
action on the runner `config.toml` (E).

### D5. The trivial image-flow gates are single jobs (revised B, critical-path pairs only)

The three trivial prepare → execution pairs on the critical path merge:
`docker-build-prepare` into `docker-build`, `supply-chain-sbom-prepare`
into `supply-chain-sbom`, `docker-promote-prepare` into `docker-promote`.
Each removes one job start — image pull, dotenv artifact upload and
download — from the critical path.

The constraint that shapes the merge, measured on the pinned images: the
official tool images (`BUILDAH_IMAGE`, `SKOPEO_IMAGE`, `ALPINE_IMAGE`)
ship no `python3`, so the merged validations live in the POSIX-sh
execution wrappers as fail-closed guards: an unset or empty input is named
and exits non-zero before any tool runs, artifact is written, or registry
reference is contacted; the recorded digest is validated as a sha256
identity; the promotion's evidence audit (every expected report exists and
is non-empty, the recorded digest equals the scanned one) runs inside the
promotion job **before** the copy. Installing `python3` at runtime was
rejected: an unpinned package install is exactly the exception the
pipeline refuses, and the validations are too small to justify an image
change (the user decision keeps the official images). The wrappers gain no
policy of their own — no flag, threshold or exit-code mapping — only the
presence-and-format guards for the inputs they themselves consume.

The complex preparations stay contract-driven on `PYTHON_IMAGE`: SAST,
secrets, SCA and IaC compute complete tool argv; the VEX matcher
preparation validates the catalogue and composes the argv with the image
verdict; the signing preparation validates every document and reconciles
the SBOM components. They are not merged for two reasons: their logic is
the class the project assigns to Python (parsing, cross-checks), and they
are not on the critical path — the analysis gates run while the image
builds, so merging them saves runner minutes, not wall-clock (SAST and
secrets even have `python3` in their images, but uniformity wins where
there is nothing to gain).

The `needs:` graph changes with the merge: `docker-build` needs no
preparation (it starts at pipeline start and guards its own inputs);
`supply-chain-sbom` needs `docker-build` only — the recorded digest
arrives as the dotenv `IMAGE_DIGEST` and is validated in-wrapper;
`docker-promote` needs the eight evidence jobs directly and audits their
artifacts in-job before the copy — a failed audit exits non-zero before
any registry write, so nothing is published and the pipeline fails with
the same guarantees as the separated audit. The contract dotenv artifacts
of the merged pairs disappear; the preparations' tests move to the
wrapper tests (the pytest stubs already exercise every wrapper path), and
AGENTS.md's gate-logic rule gains this documented exception.

### D6. Outdated pipelines are auto-canceled

The root workflow declares `workflow:auto_cancel` with
`on_job_failure: all` (the user decision of 2026-12-02: a failing gate
stops the whole pipeline) and `on_new_commit: interruptible`: a new
pipeline on a branch cancels every interruptible job of the older
pipelines on that branch as soon as it starts, and every job inherits
`default: interruptible: true`, so the whole outdated pipeline is
canceled. The feature requires the project setting "Auto-cancel redundant
pipelines" (operator action, README). Measured expectation: back-to-back
pushes to the same branch cost one pipeline, not two.

## Risks / Trade-offs

- [skopeo copy is not atomic against concurrent pushes] The same race the
  buildah promotion had (a concurrent pipeline promoting a different
  digest under the same commit tag). → Unchanged: the retained digest is
  re-read after the copy and any mismatch fails closed; two pipelines
  promoting the same commit tag is out of scope (the tag is per-commit).
- [The promotion audits its own evidence] With the merged pairs, the
  audit and the copy run in the same job. → The audit is the first thing
  the wrapper does and runs with `set -eu`: any missing, empty or
  mismatching evidence exits non-zero before the registry is contacted,
  and the retained-digest check remains the second gate after the copy.
- [The merged shell guards drift from what the tool consumes] The
  wrappers now hold presence-and-format guards. → Each guard names the
  input it protects and is tested hermetically under pytest (the same
  stub pattern as every wrapper), and the wrappers still consume no gate
  policy of their own.
- [Installer cache stores stale tarballs for retired versions] Old
  version keys accumulate in the project cache. → Bounded: the key is
  version-scoped and GitLab expires unused cache entries; no correctness
  impact (a retired version's tarball is never used — the version list
  selects the key).
- [The measured gains are runner- and registry-dependent] Cache restore and
  copy speed vary by runner disk and registry latency. → The README records
  the measured before/after on the first GitLab run of this change; the
  targets are expectations, not guarantees.

## Migration Plan

One change: the skopeo promotion, the installer cache, the merged trivial
pairs, the explicit auto-cancel (the build cache having been removed by
the second-measure decision) and the documentation land together; each is
independently safe (a buildah promotion and a direct download remain the
exact fallbacks; a merged job guards the same inputs the separated
preparation guarded). Rollback: revert the commit — the previous wrappers,
pins and job definitions return from history. After landing, the README
wall-clock section records the new measured duration next to the 6 min 05
s baseline of the single-scanner pipeline (the cold first run of this
change measured 8 min 53 s with the caches empty; the warm run is the
comparable figure).
