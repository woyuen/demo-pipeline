# Proposal

## Why

The repository already owns the reusable pieces of its supply chain — the
provider-agnostic gate scripts (`ci/secrets.sh`, `ci/sast.sh`, `ci/lib.sh`,
`ci/check-digests.sh`), the pinned tool identities (`ci/tool-images.env`), the
pnpm command surface, and a distroless production image — but nothing wires
them into a pipeline. A developer's pre-commit and pre-push hooks run those
checks locally, yet a change merged on a server is never gated by an automated
run. The pipeline is the deliverable of this project, so it has to exist.

This change adds the GitLab CI pipeline as a thin provider adapter over the
existing scripts. It implements only the stages whose tooling already exists
(lint, secrets, build, test, SAST) and lays out the remaining security stages
(IaC scan, SCA, image build, container scan, DAST, SBOM/signing) in their final
position as explicitly deferred placeholders, so later changes fill them in
without reshaping the pipeline.

## What Changes

- Add a single `.gitlab-ci.yml` at the repository root that declares four
  ordered stage waves and one job per gate. The YAML only wires stages to the
  existing `ci/` scripts and pnpm scripts; it contains no scan logic.
- **Implemented now, real jobs:**
  - Wave 1
    - `lint`: Biome format + lint through `pnpm lint`.
    - `secrets`: Kingfisher through `ci/secrets.sh`, diff-scoped by
      `BASELINE_COMMIT` resolved from `ci/baseline-commit.sh`; produces
      `reports/kingfisher.sarif`.
  - Wave 2
    - `build`: production artifact through `pnpm build`.
    - `test`: hermetic suite through `pnpm test`.
    - `sast`: Semgrep through `ci/sast.sh`, diff-scoped by
      `BASELINE_COMMIT` resolved from `ci/baseline-commit.sh`; produces
      `reports/semgrep.sarif`.
- **Declared now, deferred placeholders (never scheduled):**
  - Wave 1: `iac` (Trivy IaC/config scan) — artifact later: Trivy SARIF.
  - Wave 2: `sca` (Trivy dependency scan) — artifact later: Trivy SARIF.
  - Wave 3: `docker-build` (build and push the production image).
  - Wave 4: `container-scan` (Trivy image scan), `dast` (OWASP ZAP baseline),
    `supply-chain` (Syft SBOM in SPDX + CycloneDX, VEX in OpenVEX + CycloneDX
    VEX, Cosign attestation and signature).
- Placeholder jobs are inert: they carry a stage, a name, and a TODO comment
  naming the artifact they will later produce, but their rule set never
  schedules them, so a green pipeline stays green. No Trivy, Syft, ZAP, or
  Cosign image is pinned in `ci/tool-images.env` in this change, so the digest
  guard stays valid.
- `ci/baseline-commit.sh` is reused unchanged by the GitLab adapter: it returns
  `CI_MERGE_REQUEST_DIFF_BASE_SHA` on MR pipelines, the trunk merge-base on
  other checkouts, and prints nothing (full scan) when neither resolves. It
  never emits an all-zero SHA, so no extra all-zero guard is introduced.
- Report artifacts (`reports/kingfisher.sarif`, `reports/semgrep.sarif`) are
  published by the jobs that produce them and kept even on failure, so a
  failing gate still yields its evidence.
- Update `README.md` to document the pipeline and its deferred stages.

## Capabilities

### New Capabilities

None. The pipeline's behavior belongs to the existing supply-chain toolchain
capability, which already owns the gate scripts, the digest guard, and the
hook gates; this change adds the pipeline requirements to it.

### Modified Capabilities

- `build-toolchain`: add the CI pipeline requirements — the provider adapter
  boundary and stage order, the real jobs and their diff-scoped baseline, the
  deferred-placeholder contract, and the SARIF report publication. Existing
  requirements (gate scripts, pinned images, digest guard, hook gates) are
  unchanged.

## Impact

- New file: `.gitlab-ci.yml` (provider adapter only).
- Modified: `README.md` (document the pipeline and deferred stages).
- Reused unchanged: `ci/secrets.sh`, `ci/sast.sh`, `ci/lib.sh`,
  `ci/baseline-commit.sh`, `ci/tool-images.env` (no new image pins),
  `package.json` scripts.
- No production code, no API route, and no product behavior changes.
- Out of scope for this change: the implementations behind every placeholder
  job (IaC scan, SCA, image build and push, container scan, DAST,
  SBOM/VEX/signing), OIDC trust wiring, the GitLab Container Registry, a
  second CI provider, and every product feature (auth, notes, admin).
