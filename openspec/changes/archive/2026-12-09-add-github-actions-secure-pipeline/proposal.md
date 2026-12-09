# Proposal

## Why

The GitHub adapter carries the `check`, `build`, and `package` stages; the
`secure` stage — the supply-chain evidence chain over the staged image (CBOM,
SBOM, VEX matching, signing) and the promotion that publishes it — remains
GitLab-only, the README's last documented deferral. The package port named this
port its planned consumer ("the future `secure`-stage port downloads it by
name"), and no GitHub-side scan or promotion can exist until the digest and the
analysis evidence live inside one run. Every platform fact the port needs is
one real run away, exactly as the three earlier ports were.

## What Changes

- Add `.github/workflows/secure.yml`: one workflow per GitLab stage, one job
  per secure-stage job (`cbom-repo`, `cbom-image`, `cbom-merge-prepare`,
  `cbom-merge`, `supply-chain-sbom`, `supply-chain-vex-prepare`,
  `supply-chain-vex`, `supply-chain-sign-prepare`, `supply-chain-sign`,
  `docker-promote`), each running the identical committed command its GitLab
  counterpart runs, scheduled by the same dependency edges, with its evidence
  published even on failure.
- GitHub's run-scoped artifacts end at the workflow boundary, and the
  promotion's in-job audit needs the complete evidence set — the four analysis
  gates' SARIF evidence and the staged digest — inside one run. The port
  therefore redeclares those cross-stage producers as twins inside
  `secure.yml`, generalizing the measured precedent the build port set with its
  own `grype-db` twin: `docker-build` (the byte-identical twin of the package
  workflow's job — buildah build, `:staging` push, digest recording), `grype-db`
  (the prefetch twin), and the four analysis pairs (`sast-prepare` + `sast`,
  `secrets-prepare` + `secrets`, `sca-prepare` + `sca`, `iac-prepare` + `iac`).
  `package.yml`, `check.yml`, and `build.yml` are untouched and keep running as
  the standalone stage mirrors; the price is that each commit and pull request
  runs the analysis gates and the image build a second time, parallel to their
  standalone runs (the twins add no wall-clock to the secure workflow's own
  critical path: the image build and the sign chain).
- Registry: ghcr.io with the per-job workflow token, the mapping the package
  port measured. The jobs that pull the staged image (`cbom-image`,
  `supply-chain-sbom`) map the wrapper's registry variables and grant
  `packages: read` at job level; the jobs that write to the registry (the
  `docker-build` twin, the Cosign driver `supply-chain-sign`, and
  `docker-promote`) grant `packages: write` at job level. No repository secret
  anywhere; a fork's read-only token fails the pushing jobs closed and the
  promotion never runs.
- Evidence and contracts travel as named artifacts loaded as data by
  `ci/load-contract.sh` — the transport every port already uses. The staged
  digest is consumed by name from the twin's artifacts (`image-digest`,
  `image-digest-contract`), exactly the handoff the package port promised; the
  promotion downloads every audited report by name into `reports/` before the
  committed wrapper audits them.
- The tools produce what they produce on GitLab (no new tool, no new pin — the
  CBOMkit-theia image is already in `ci/tool-images.env`): Semgrep, Kingfisher,
  Grype, and Trivy twins produce their SARIF/JSON evidence; cdxgen catalogues
  the repository CBOM and CBOMkit-theia the image CBOM; cyclonedx-cli validates
  the merged CBOM; Syft emits the SBOM in SPDX, CycloneDX, and native form; the
  Grype matcher applies the committed OpenVEX and carries the image blocking
  verdict; Cosign attaches the four attestation bundles (SBOM SPDX, SBOM
  CycloneDX, OpenVEX, CBOM), signs the digest with the in-job ephemeral key
  pair, and verifies offline; skopeo publishes the immutable `<commit SHA>` tag
  in ghcr.io and records the registry-retained digest.
- The wiring suite (`test/gates/test_github_adapter_wiring.py`) gains the
  (secure workflow, secure template) descriptor and learns the amended
  permission contract — several job-scoped registry writes plus the pulling
  jobs' scoped read — each enforced also on non-conforming in-memory
  mutations.
- `README.md`: the secure workflow joins the GitHub adapter section (parity,
  the twins' documented deviation, the registry mapping, the fork-PR
  behavior), and the deferral sentence is gone — every GitLab stage is ported.
- The change's open platform questions, frozen by one real run like every
  port's facts: whether the runner hosts the pinned theia image as the `iac`
  job's container form (entrypoint cleared) or needs the runtime fallback, and
  whether a sibling job's `packages: read` token can pull the package the
  `docker-build` twin pushed seconds earlier in the same run.

## Capabilities

### New Capabilities

None. A second provider adapter over the same gate and evidence chain — the
same extension the check, build, and package ports made.

### Modified Capabilities

- `build-toolchain`: add the GitHub secure-stage requirement (job-for-job
  parity with the GitLab secure template, the in-run twins for every
  cross-stage producer so the promotion audits the complete evidence set,
  the registry mapping with its scoped permissions, the fork-PR
  fail-closed consequence); amend the least-privilege token requirement
  (several jobs write to the platform registry — image build, signing driver,
  promotion — and the image-pulling jobs grant `packages: read` at job level);
  amend the wiring-suite requirement (the secure pair joins the enforced
  descriptors, and the new permission shapes carry non-conforming-mutation
  coverage).

## Impact

- New files: `.github/workflows/secure.yml` (adapter only).
- Modified: `test/gates/test_github_adapter_wiring.py` (the new descriptor,
  the amended permission checks, mutation coverage), `README.md`.
- Reused unchanged, byte for byte: every secure-stage wrapper
  (`ci/run-cbom-repo.sh`, `ci/run-cbom-image.sh`, `ci/run-cbom-merge.sh`,
  `ci/run-sbom.sh`, `ci/run-vex.sh`, `ci/run-sign.sh`,
  `ci/run-docker-promote.sh`), the twins' wrappers (`ci/run-docker-build.sh`,
  `ci/run-sast.sh`, `ci/run-secrets.sh`, `ci/run-sca.sh`, `ci/run-iac.sh`),
  every `ci/gates/` module, every installer, `ci/load-contract.sh`,
  `ci/tool-images.env`, the GitLab adapter and its templates, the other three
  GitHub workflows, the pnpm command surface.
- Runner compute grows: the four analysis gates and the image build run a
  second time per commit and pull request, inside the secure workflow,
  parallel to their standalone stage runs — the accepted price of GitHub's
  run-scoped artifact boundary; the documented alternative (cross-run
  transport) is rejected in design.md.
- Out of scope (explicitly not covered): no change to any wrapper, installer,
  gate module, verdict, or blocking policy; no change to the GitLab adapter or
  its templates; no change to the check, build, or package workflows; no new
  tool, tool version, or image pin; no OIDC and no keyless signing (the in-job
  ephemeral key pair stays the signing path, the boundary both adapters
  document); no repository secret or long-lived registry credential; no
  cross-run artifact transport and no reusable-workflow orchestration (rejected
  alternatives, design.md); no product code, no API route (nothing BREAKING),
  no Dockerfile or migration change.
