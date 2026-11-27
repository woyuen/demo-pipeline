# Proposal

## Why

The pipeline declares a `package` stage in its final position, but its only
job, `docker-build`, is an inert placeholder: nothing ever builds the
production image, so there is no image digest to scan, sign or attest. Every
remaining security stage (`container-scan`, `dast`, `supply-chain`) is blocked
behind that missing artifact. A daemon-dependent build (Docker-in-Docker) would
also require a privileged runner, which a secure supply chain should not need.

This change turns that placeholder into a real build job that builds the image
with buildah, without a daemon and without elevated privileges, pushes it to
the project registry under the `staging` tag, and records the digest the
registry retained. The container scan then reads that exact digest from the
registry — the image is addressed by digest everywhere after the push, so a
later pipeline overwriting `staging` cannot affect it — and a promotion job
publishes the scanned image under the immutable `<commit SHA>` tag only when
the scan passed. The owner chose this staging-scan-promote flow over the
scan-before-push design: the GitLab project registry is access-controlled and
the final reference is never created before the gate, which keeps the
published surface clean while letting the scanner consume the image the
registry actually stores.

## What Changes

- Add the pinned buildah tool image (`BUILDAH_IMAGE`) to the single pinned
  image source `ci/tool-images.env`, reference it as `$BUILDAH_IMAGE` in the
  root `variables:` block, and make the digest guard require the entry. No
  image digest literal is written in a script or in a job body.
- Extend `ci/docker-build.sh` (provider-agnostic, POSIX shell) to own the
  build-and-stage step: it builds `Dockerfile` from the repository root,
  authenticates with the per-job ephemeral registry credentials (password on
  standard input), pushes the image to `<registry image path>:staging`, reads
  the digest the registry retained from buildah's `--digestfile`, and records
  `reports/image-digest.txt` plus a `reports/image.env` dotenv artifact. It
  fails closed, naming the missing prerequisite, when the `Dockerfile`, the
  build tool, the registry configuration or the credentials are absent, or
  when the build, the push or the digest fails — and it never creates the
  final `<commit SHA>` reference and never prints a credential.
- Add `ci/container-scan.sh`: Trivy scans the image **by digest**
  (`<registry image path>@sha256:<IMAGE_DIGEST>`) from the registry with the
  per-job ephemeral credentials passed through the scanner's documented
  environment, on the already pinned `TRIVY_IMAGE`, writing
  `reports/trivy-image.sarif`, and blocking on CRITICAL/HIGH findings that no
  VEX statement justifies (MEDIUM/LOW reported, scan error blocks in every
  mode) — the same policy as the existing Trivy gates. It consumes the
  prefetched `trivy-db` cache and never downloads a database.
- Add `ci/docker-promote.sh`: only after the scan passed, it pulls the staged
  image **by digest**, pushes it to `<registry image path>:<commit SHA>`,
  re-reads the digest the registry retained for the promoted tag, and fails
  closed naming both digests unless it equals the scanned digest. The
  promotion preserves the digest by construction and verifies it at runtime.
- Replace the inert `docker-build` placeholder in `ci/templates/deferred.yml`
  with the real job in a new `ci/templates/package.yml` module (stage
  `package`, pinned buildah image, rootless storage, no `extends: .node`, one
  `ci/docker-build.sh` call, digest artifacts published even when the job
  fails). The registry is the carrier between jobs; no image artifact is
  uploaded.
- Add the real `container-scan` and `docker-promote` jobs in a new
  `ci/templates/secure.yml` module: the scan (`needs: [docker-build, vuln-db]`,
  `dependencies: [docker-build]`, `trivy-db` cache with `policy: pull`, SARIF
  `when: always`) and the promotion (`needs: [docker-build, container-scan]`,
  `dependencies: [docker-build]`, pushed-digest artifacts `when: always`).
  Remove `container-scan` from `ci/templates/deferred.yml`; `dast` and
  `supply-chain` stay inert.
- Record the registry authentication model used in this change
  (GitLab-provided, per-job ephemeral `CI_REGISTRY_USER` /
  `CI_REGISTRY_PASSWORD`, never a committed or project-configured secret).
  This supersedes the earlier "exchange an OIDC id_token for registry
  credentials" assumption, which GitLab does not support for the Container
  Registry; the context is to be amended in the implementation change rather
  than in this planning change.
- Update `README.md` with the new `package` and `secure` jobs, the
  staging-scan-promote flow and its guarantee, the artifacts, and how to
  refresh the buildah pin.

## Capabilities

### New Capabilities

None. Building, scanning and publishing the production image are pipeline
behaviors of the existing supply-chain toolchain capability, which already
owns pinned tool images, the digest guard, and the provider adapter boundary.

### Modified Capabilities

- `build-toolchain`: the "Implemented gate jobs" requirement gains
  `docker-build`, `container-scan` and `docker-promote`; the "Deferred stages
  are inert" requirement drops `container-scan`; new requirements define the
  build contract (staging push, registry-retained digest, fail-closed
  behavior), the promotion gate (final tag only after the scan passed, pulled
  by digest, digest-preserving), the scan from the registry, the immutable
  commit tag, ephemeral registry credentials, and digest evidence publication.

## Impact

- New files: `ci/templates/package.yml`, `ci/templates/secure.yml`; scripts
  `ci/docker-build.sh`, `ci/container-scan.sh`, `ci/docker-promote.sh`;
  ShellSpec suites `spec/docker_build_spec.sh`, `spec/container_scan_spec.sh`,
  `spec/docker_promote_spec.sh`.
- Modified: `.gitlab-ci.yml` (buildah image variable, include of the package
  and secure modules), `ci/templates/deferred.yml` (remove `docker-build` and
  `container-scan`), `README.md`, `ci/lib.sh` (shared registry and gate
  helpers). `ci/tool-images.env` and `ci/check-digests.sh` gain only
  `BUILDAH_IMAGE`; `TRIVY_IMAGE` is reused unchanged for the image scan.
- Unchanged: `Dockerfile` (already multi-stage, digest-pinned, distroless,
  non-root), `package.json` scripts, production code, and every public API
  route.
- No product behavior changes. The first CI run must observe the staged
  digest equal to the digest the scan consumed and the digest the promotion
  published; any mismatch fails the pipeline.
- Out of scope for this change:
  - DAST (`dast` stays inert; its report stays the deferred ZAP report);
  - the SBOM, VEX, Cosign attestation and signature (`supply-chain` stays
    inert; its artifacts stay the deferred SPDX + CycloneDX SBOMs and OpenVEX
    + CycloneDX VEX);
  - promotion/tag policy beyond the immutable commit tag and the `staging`
    handoff tag (no release tags, no floating `latest`);
  - registry retention, staging-tag cleanup, multi-architecture builds, and
    any change to the runtime image itself.
