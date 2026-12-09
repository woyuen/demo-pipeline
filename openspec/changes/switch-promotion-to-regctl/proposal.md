# Proposal

## Why

The promotion — the pipeline's trust root, the only writer of the immutable
`<commit SHA>` tag — runs on `quay.io/skopeo/stable`, digest-pinned in the
single source. Measured twice in two days (2026-12-08 and 2026-12-09): quay
rebuilds the stream's tags — including the versioned `v1.25.1` tag — and
garbage-collects the previously pinned manifest, so the runner's pull 404s
and the pipeline breaks until the pin is re-resolved. quay's `stable` stream
is a moving channel, not a retained artifact: digest immutability holds only
while the object exists, and quay's policy reclaims unreferenced manifests.
The skopeo project's GitHub releases ship no binaries at all (measured:
`assets: []` on v1.25.2), so the pipeline's proven pattern — install the tool
at job start from a checksum-verified release, version pinned in
`ci/tool-versions.list` (grype, cosign, syft, cdxgen) — has no skopeo
counterpart. The tools that do publish release binaries with registry-copy
semantics are regctl (regclient) and crane (go-containerregistry); regctl is
purpose-built for registry operations, its `image copy` preserves the
manifest digest, and its releases publish per-asset sigstore signatures. The
cyclonedx-cli precedent already covers releases without a checksums sidecar:
the committed digest of the asset is the integrity pin, verified in-repo.

## What Changes

- Replace the skopeo image with an install-script promotion: the promotion
  jobs of both adapters run the pinned Alpine base (the grype-db shape) and
  install regctl at job start from `ci/install-regctl.sh` — version and
  committed asset digest pinned in `ci/tool-versions.list`
  (`REGCTL_VERSION`, `REGCTL_SHA256`), the release tarball cached in the
  project tarball cache and verified against the committed digest before
  use. No quay dependency remains: nothing that quay rebuilds or
  garbage-collects can break the pipeline again.
- Rewrite `ci/run-docker-promote.sh`'s registry calls from skopeo to regctl
  (`regctl auth login` for the ephemeral per-job credentials, `regctl image
  copy` for the single registry-to-registry transfer, `regctl manifest get`
  for the retained-digest fresh-output check), keeping every guard, the
  in-job evidence audit, the by-digest addressing, and the digest-equality
  fail-closed checks unchanged.
- Remove `SKOPEO_IMAGE` from `ci/tool-images.env` and from the GitLab root
  variables; the promotion job's image in `ci/templates/secure.yml` and
  `.github/workflows/secure.yml` becomes the pinned `ALPINE_IMAGE` runtime
  fallback. The digest-refresh saga of the skopeo pin ends.
- Update the two adapter wiring suites (the promotion's hosting data: a
  fallback with the chained installer, no container image entry) and the
  README (the promotion's registry trial re-measured with regctl, the
  digest-preservation fact re-frozen, the skopeo GC incidents recorded as
  resolved by this change).
- Re-measure on the local registry trial before landing: regctl's copy
  preserves the manifest digest (the promotion's core measured fact), the
  authentication failure fails closed, and the fresh-output check reads the
  retained digest of the promoted tag.
- No change to any gate module, verdict, blocking policy, contract format,
  or evidence layout; no change to the check, build, or package workflows'
  logic; the promotion's behavioral contract (audit before copy, by-digest
  source, digest equality, fail-closed) is preserved requirement for
  requirement.

## Capabilities

### New Capabilities

None. The promotion keeps every behavior the pipeline contracts freeze; only
the tool that performs the copy changes.

### Modified Capabilities

- `build-toolchain`: the promotion is performed by a release-pinned tool
  binary (regctl), not by a digest-pinned tool image; the version and the
  committed asset digest join `ci/tool-versions.list`'s single source; the
  skopeo image pin leaves `ci/tool-images.env`; the promotion jobs' hosting
  becomes the pinned Alpine base in both adapters.

## Impact

- New file: `ci/install-regctl.sh` (the committed-digest installer pattern,
  the twin of `ci/install-cyclonedx-cli.sh`).
- Modified: `ci/run-docker-promote.sh` (registry calls), `ci/tool-versions.list`
  (two new entries), `ci/tool-images.env` (one entry removed),
  `.gitlab-ci.yml` (root variables), `ci/templates/secure.yml` and
  `.github/workflows/secure.yml` (promotion hosting),
  `test/gates/test_adapter_wiring.py` and
  `test/gates/test_github_adapter_wiring.py` (hosting data),
  `README.md`.
- Reused unchanged: every gate module, every other wrapper and installer,
  `ci/lib.sh` (the committed-digest verify helper the cyclonedx-cli
  installer uses), the contract transport, the pnpm command surface, the
  check/build/package workflows' logic.
- Out of scope: no change to any scan, gate, verdict or blocking policy; no
  change to the contract format or the evidence set the promotion audits;
  no change to the registry mapping or the per-job credential model; no
  change to the other stage jobs of either adapter; no crane adoption; no
  sigstore/keyless verification of the regctl binary (the committed digest
  is the anchor — the offline, operator-owned form, the boundary both
  adapters already document for signing); no liveness-check job (the
  fragility this change removes — quay GC — makes it moot for the
  promotion; it remains noted for the remaining image pins).
