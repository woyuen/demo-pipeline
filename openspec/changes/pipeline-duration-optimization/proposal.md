# Proposal

## Why

The single-scanner pipeline measured **6 min 05 s** end to end (README). The
remaining time is structural, not tool work: the image build re-downloads the
whole dependency tree and the base layers on every pipeline (buildah storage
is ephemeral), the promotion transfers the image twice (buildah pull + push
instead of one registry-to-registry copy), and every supply-chain job
re-downloads its release tarball. A local measurement shows the tools
themselves are negligible (Syft catalogue 4 s, Grype matcher 2–4 s) — the
time lives in transfers and job starts. The user decided on 2026-12-02 to
pursue four of the studied optimizations (A, C, D, E) and rejected merging
the supply-chain job pairs (B), keeping one tool job per official tool.

## What Changes

- **The image build caches its layers across pipelines** (A). The buildah
  storage root is persisted in a project cache whose key is scoped to the
  branch (`$CI_COMMIT_REF_SLUG`) and keyed on the build inputs (the
  `Dockerfile` and the lockfiles), so an unchanged `RUN pnpm ci` layer is
  reused instead of re-downloading the dependency tree. The cache is
  therefore **branch-isolated**: a merge-request pipeline can only ever
  populate its own branch's cache namespace, never the one the protected
  branch reads — poisoning the protected branch's build cache would require
  the merge itself. A cache entry that is unusable (missing, corrupt,
  storage-format incompatible) falls back to a full cold build, which fails
  closed exactly as today. The recorded digest stays the registry-retained
  digest of the *push*, whatever the cache reused.
- **The promotion copies the staged manifest instead of pull-then-push** (C).
  `skopeo copy` streams registry-to-registry from the staged **digest** to
  the commit tag, and the digest-equality verification is unchanged: the
  job re-reads the digest the registry retains for the promoted tag and
  fails closed naming both digests on any mismatch. The promotion runs in a
  digest-pinned `SKOPEO_IMAGE`; `BUILDAH_IMAGE` keeps serving the build job.
- **The installers reuse the release tarball from the project cache** (D).
  Each `ci/install-*.sh` fetches the release's published checksums file
  fresh on every run and verifies the tarball against it before use — the
  tarball may come from the cache (keyed by tool version), but its
  integrity is proven at every run exactly as if it had been downloaded. A
  checksum fetch failure or mismatch fails closed, naming the tool.
- **The runner image-pull policy is documented** (E, documentation only):
  `pull_policy = ["if-not-present"]` in the runner `config.toml` — safe
  because every image is digest-pinned — is already described in the
  README; the change verifies the description is current and adds the
  measured effect of following it.
- Rejected (user decision 2026-12-02): merging the three supply-chain job
  pairs into fewer jobs (B) — the per-tool job layout is kept.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: the image-build requirement gains a layer-cache
  requirement with its branch-isolation and fall-back conditions; the
  promotion requirement is modified (one registry-to-registry copy by
  digest instead of pull-then-push, same digest-equality verification); the
  pinned-tooling requirement is modified (release tarballs may be cached,
  but the checksums file is always fetched fresh and verified); the
  image-variable requirement is modified (`SKOPEO_IMAGE` joins the
  enumeration and the digest guard requires it).

## Impact

- Pipeline adapter: the `docker-build` job gains a project cache (storage
  root under the project directory, ref-scoped content-keyed key); the
  `docker-promote` job moves from `$BUILDAH_IMAGE` to `$SKOPEO_IMAGE` and
  runs `ci/run-docker-promote.sh` rewritten around `skopeo copy`; the
  root `variables:` block gains `SKOPEO_IMAGE`.
- Wrappers: `ci/run-docker-build.sh` points the containers-storage
  configuration into the cacheable storage root and keeps building and
  pushing exactly as today; `ci/run-docker-promote.sh` is rewritten around
  `skopeo copy` with the same digest-equality audit; `ci/lib.sh`'s
  installer helpers gain the cached-tarball path; `ci/install-*.sh` use it.
- Pinning: `ci/tool-images.env` gains `SKOPEO_IMAGE`; the digest guard and
  its tests require the new entry (test first).
- Documentation: README runner-pull-policy and trial sections updated with
  the measured numbers.
- Not affected: the gates and their verdicts (no scan, validation or
  threshold changes), the supply-chain job layout (B rejected), the
  registry flow's guarantees (staging tag, digest handoff, promotion
  verification), the product API and its specs, and the local hooks.

## Out of Scope

- No merging of the supply-chain job pairs and no change to the
  preparation → execution alternation (rejected as B).
- No cache that is not branch-isolated and content-keyed: an unscoped
  build-layer cache would be poisonable by any merge-request pipeline and
  is explicitly out of scope.
- No change to what is scanned or verified: the SBOM, matcher, signing,
  promotion audit and all fail-closed validations stay exactly as they are.
- No runner-side automation beyond the documented `pull_policy` (the
  change documents it; applying it is a runner operator action).
- No new vulnerability scanning, no second scanner, no change to the
  severity thresholds.
