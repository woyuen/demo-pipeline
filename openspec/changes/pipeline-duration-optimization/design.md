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

The user decided on 2026-12-02: pursue the build-layer cache (A, conditioned
on the security analysis below), the registry-to-registry promotion copy
(C), the installer tarball cache (D) and the runner pull-policy verification
(E); reject merging the supply-chain job pairs (B) — one tool job per tool
is kept.

## Goals / Non-Goals

Goals: cut the critical path without touching any gate, verdict, validation
or fail-closed behavior; every cache introduced is either integrity-verified
at every use or branch-isolated against untrusted writes.

Non-Goals: merging the supply-chain job pairs; any change to the scans, the
severity thresholds, the contract-driven preparation model, or the
registry flow's guarantees (staging tag, digest handoff, promotion
verification); runner automation beyond the documented `pull_policy`.

## Decisions

### D1. The build cache is a persisted buildah storage root, branch-scoped and content-keyed

`ci/run-docker-build.sh` points the containers-storage configuration into a
directory under the project (the pattern the wrapper already uses for the
build storage), and the `docker-build` job declares that directory as a
GitLab project cache whose key is:

```
key:
  files: [Dockerfile, pnpm-lock.yaml]   # content hash of the build inputs
  prefix: $CI_COMMIT_REF_SLUG           # branch scoping
```

The file-hash makes a Dockerfile or lockfile change invalidate the cache; the
ref-slug prefix isolates branches. Layer reuse is then buildah's own
instruction-level cache over the restored storage.

**Security analysis (the condition the user attached to A):** a build-layer
cache is a "trust what a previous pipeline produced" mechanism. The threat is
a pipeline controlled by an attacker (a merge request from a non-protected
branch) populating the cache the protected branch later reads, so that
poisoned layers are reused as cache hits without re-executing the build
steps — a compromise the scanners cannot fully catch (arbitrary malware is
not a CVE). The branch-scoped prefix closes this: an attacker's pipeline can
only ever read and populate its own ref's namespace, and the namespace the
protected branch reads is written exclusively by pipelines of the protected
branch — reaching it requires the merge, which is the protected branch's
existing trust boundary. Two residual points are verified during
implementation: (1) the login credential is written outside the persisted
storage root (buildah's auth file lives in the user config/XDG path, not in
the graphroot — asserted by the wrapper); (2) restore of the storage root
across runners is compatible within the pinned buildah version and vfs
driver, and any restore failure degrades to a cold build, never to a broken
pipeline. The digest recorded for the handoff always comes from the push
result (`--digestfile`), so a cache hit cannot change the identity the scan
consumes.

Measured expectation: the cold in-image dependency install (~30–60 s) and
the base-image pulls disappear on warm runs; the build drops by roughly
1–3 minutes. Verified on the first GitLab run of this change (the README
wall-clock section is updated with both numbers).

Rejected alternatives: `--cache-repo` (buildah's registry-backed cache)
pushes and pulls cache manifests **by tag** from the project registry —
every pipeline of the project can write the registry, so an MR pipeline
could poison a cache tag the protected branch pulls; the same poisoning
flaw without the tag namespace isolation a GitLab project cache gets from
the ref-slug key. A cache mount (`RUN --mount=type=cache`) does not persist
across ephemeral CI jobs at all.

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

## Risks / Trade-offs

- [Restored storage corrupt or incompatible] A cache entry restored across
  runners could be unreadable by the pinned buildah (version drift,
  truncated archive). → The wrapper treats every storage failure as a cold
  build: it must never fail the pipeline because a cache entry is unusable,
  and the build must produce the same staging guarantees either way
  (spec scenario "An unusable cache entry falls back to a cold build").
- [Cache poisoning] A non-protected-branch pipeline writing the cache the
  protected branch reads. → Closed by the ref-slug prefix in the cache key
  (D1); the delta carries the isolation scenario.
- [skopeo copy is not atomic against concurrent pushes] The same race the
  buildah promotion had (a concurrent pipeline promoting a different
  digest under the same commit tag). → Unchanged: the retained digest is
  re-read after the copy and any mismatch fails closed; two pipelines
  promoting the same commit tag is out of scope (the tag is per-commit).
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

One change: the build cache, the skopeo promotion, the installer cache and
the documentation land together; each is independently safe (a cold build,
a buildah promotion and a direct download remain the exact fallbacks).
Rollback: revert the commit — the previous wrappers, pins and job
definitions return from history. After landing, the README wall-clock
section records the new measured duration next to the 6 min 05 s baseline
of the single-scanner pipeline.
