# Proposal

## Why

The single-scanner pipeline measured **6 min 05 s** end to end (README). The
remaining time is structural, not tool work: the promotion transfers the
image twice (buildah pull + push instead of one registry-to-registry copy),
and every supply-chain job re-downloads its release tarball. A local
measurement shows the tools themselves are negligible (Syft catalogue 4 s,
Grype matcher 2–4 s) — the time lives in transfers and job starts. The user
decided on 2026-12-02 to pursue four of the studied optimizations (C, D, E)
and the selective merge of the trivial prepare-run pairs, and rejected
merging the non-trivial supply-chain job pairs (B), keeping one tool job
per official tool. A build-layer cache was part of the original scope (A)
and is removed in a second measure the same day: the cold build is under
the 3-minute line the decision table draws (measured 75 s locally, ~2–3
minutes in CI), while the persisted buildah storage cost more to fill and
save than the warm run saved.

## What Changes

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
- **The trivial prepare → execution pairs on the critical path merge into
  single jobs** (revised user decision 2026-12-02, second measure): the
  image build, the SBOM catalogue and the promotion validate the trivial
  inputs they consume directly in their POSIX-sh wrappers — fail-closed,
  naming what is missing, hermetically tested — removing three job starts
  from the critical path. The official tool images are kept (measured on
  the pinned `BUILDAH_IMAGE`, `SKOPEO_IMAGE` and `ALPINE_IMAGE`: none ships
  `python3`, so no preparation moves into them); the gates whose
  preparation parses documents or computes complete argv (SAST, secrets,
  SCA, IaC, the VEX matcher and the signing preparations) keep the
  contract-driven preparation → execution model on `PYTHON_IMAGE`.
- **Outdated pipelines are canceled** (explicit adapter declaration +
  documentation): `workflow:auto_cancel:on_new_commit: interruptible` on
  top of the existing `on_job_failure: all`, so a new pipeline on a branch
  cancels the outdated running ones (every job inherits
  `interruptible: true`); the feature requires the project setting
  "Auto-cancel redundant pipelines" (operator action).
- Revised (user decision 2026-12-02, second measure): merging the
  supply-chain job pairs into fewer jobs (B) stays rejected for the pairs
  whose preparation is non-trivial — the VEX matcher and signing
  preparations parse and cross-check documents, and the SAST, secrets, SCA
  and IaC preparations compute complete argv — and is adopted for the three
  trivial critical-path pairs above.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: the promotion requirement is modified (one
  registry-to-registry copy by digest instead of pull-then-push, same
  digest-equality verification); the pinned-tooling requirement is modified
  (release tarballs may be cached, but the checksums file is always fetched
  fresh and verified); the image-variable requirement is modified
  (`SKOPEO_IMAGE` joins the enumeration and the digest guard requires it);
  the trivial image-flow gates become single jobs (the ADDED requirement
  below). The build keeps its cold, ephemeral storage: no layer-cache
  requirement is added (the measured decision — the build sits under the
  3-minute line).

## Impact

- Pipeline adapter: the `docker-promote` job moves from `$BUILDAH_IMAGE` to
  `$SKOPEO_IMAGE` and runs `ci/run-docker-promote.sh` rewritten around
  `skopeo copy`; the root `variables:` block gains `SKOPEO_IMAGE`; the root
  `workflow:` gains the explicit redundant-pipeline auto-cancel; the
  `docker-build` job keeps no project cache (the measured decision removes
  it — the build stays cold and ephemeral).
- Merged pairs (revised decision): `docker-build-prepare`,
  `supply-chain-sbom-prepare` and `docker-promote-prepare` are removed —
  the `docker-build` job starts at pipeline start guarding its own inputs,
  `supply-chain-sbom` needs `docker-build` only (the recorded digest
  arrives as the dotenv `IMAGE_DIGEST`, validated in-wrapper), and
  `docker-promote` needs the eight evidence jobs directly, auditing their
  artifacts in-job before the copy. The `gates.docker_build` module and
  the `gates.supply_chain sbom` entry leave the pipeline; their
  validations move to the wrapper tests.
- Pinning: `ci/tool-images.env` gains `SKOPEO_IMAGE`; the digest guard and
  its tests require the new entry (test first).
- Wrappers: `ci/run-docker-build.sh` validates its inputs fail-closed and
  keeps building cold and pushing exactly as today (no storage conf — the
  persisted-storage experiment is removed with the cache);
  `ci/run-docker-promote.sh` is rewritten around `skopeo copy`, gains the
  in-job evidence audit before the copy, and keeps the digest-equality
  verification; `ci/run-sbom.sh` validates the digest contract it
  consumes; `ci/lib.sh`'s installer helpers gain the cached-tarball path;
  `ci/install-*.sh` use it.
- Documentation: README runner-pull-policy, the build-storage note (no
  layer cache; the fuse-overlayfs option is an operator-verified
  alternative), outdated-pipeline auto-cancel and trial sections updated
  with the measured numbers; AGENTS.md's gate-logic rule gains the
  documented exception for the merged trivial pairs.
- Not affected: the gates and their verdicts (no scan, validation or
  threshold changes), the non-trivial supply-chain job layout (B stays
  rejected for the VEX matcher and signing pairs), the registry flow's
  guarantees (staging tag, digest handoff, promotion verification), the
  product API and its specs, and the local hooks.

## Out of Scope

- No merging of the non-trivial gate pairs: SAST, secrets, SCA, IaC and the
  VEX matcher and signing pairs keep the contract-driven preparation →
  execution alternation (B stays rejected there; the three trivial
  critical-path image-flow pairs merge, see What Changes). No official
  tool image is replaced by host binaries, and no `python3` is installed
  at runtime into a tool image.
- No build-layer cache at all (the measured decision): the cold build sits
  under the 3-minute line, the persisted-storage fill and save cost more
  than the warm run saved, and the fuse-overlayfs alternative requires
  runner privileges — an operator decision, out of scope here.
- No change to what is scanned or verified: the SBOM, matcher, signing,
  promotion audit and all fail-closed validations stay exactly as they are.
- No runner-side automation beyond the documented `pull_policy` (the
  change documents it; applying it is a runner operator action).
- No new vulnerability scanning, no second scanner, no change to the
  severity thresholds.
