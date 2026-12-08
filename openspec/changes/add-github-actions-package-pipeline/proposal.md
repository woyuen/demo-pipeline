# Proposal

## Why

The GitHub adapter carries the `check` and `build` stages; the `package`
and `secure` stages remain GitLab-only (the README's documented deferral:
"until the adapter's patterns are measured on real runs"). The package stage
— the image build with its staging push — is the next stage in the porting
sequence and the gate the whole image chain hangs on: no GitHub-side scan or
promotion can exist until the image is staged and its digest recorded. The
local emulation capability (the `add-local-pipeline-emulation` change) now
shortens the wiring loop, and one real run freezes the platform facts,
exactly as the check and build ports did.

## What Changes

- Add `.github/workflows/package.yml`: one workflow per GitLab stage, one
  job per package-stage job — `docker-build` — running the identical command
  its GitLab counterpart runs (the committed `ci/run-docker-build.sh`,
  byte for byte), `needs:`-free so it starts at run start like the GitLab
  `needs: []`, with no gate flag, threshold, or exit-code mapping in the
  workflow. Buildah produces what it produces on GitLab: the staged image and
  the recorded digest (`reports/image-digest.txt`, `reports/image.env`).
- The staging push targets ghcr.io with the per-job workflow token — the
  GitHub twin of GitLab's ephemeral `CI_REGISTRY_USER`/`CI_REGISTRY_PASSWORD`
  pair: the job environment maps `CI_REGISTRY=ghcr.io`, the literal lowercase
  `CI_REGISTRY_IMAGE` of this repository, `CI_REGISTRY_USER` from the actor,
  and `CI_REGISTRY_PASSWORD` from the per-job token; `packages: write` is
  granted at the job level only. No repository secret, no long-lived
  credential — and on a fork's pull request the read-only token makes the
  push job fail closed, the documented fork-safety consequence.
- The digest evidence is published as named artifacts even on failure — the
  artifact-plus-loader pattern the check and build workflows already use —
  so the future `secure`-stage port consumes exactly the staged digest.
- The buildah hosting form is the change's one open platform question: the
  job `container:` on the pinned buildah image (the GitLab form, vfs and
  chroot) is the first candidate, with the measured runtime fallback (the
  image invoked through the container runtime on the runner) as the
  alternative; one real run decides and the measured form is frozen in
  comments, per the adapter's precedent.
- The wiring suite (`test/gates/test_github_adapter_wiring.py`) gains the
  (package workflow, package template) descriptor; the Semgrep image-pinning
  rule and the lefthook schema check already glob `.github/workflows/*.yml`
  and cover the new file unchanged.
- Cleanup folded in: remove the temporary database-listing diagnostic step
  from the build workflow's `grype-db` job — its own comment retires it now
  that the real runs proved the handoff (`fix-grype-db-cache-handoff`).
- `README.md`: the package workflow joins the GitHub adapter section
  (parity, the registry target and its ephemeral credential, the fork-PR
  behavior, the digest-refresh procedure now naming `package.yml`), and the
  deferral sentence shrinks to the `secure` stage only.

## Capabilities

### New Capabilities

None. A second provider adapter over the same single-job gate — the same
extension the check and build ports made.

### Modified Capabilities

- `build-toolchain`: add the GitHub package-stage requirement (job-for-job
  parity with the GitLab package template, the per-job token's ghcr.io
  mapping, the digest artifacts published on failure); amend the
  least-privilege token requirement (the one job that pushes to the
  registry grants itself `packages: write` at job level only, a fork's
  read-only token failing it closed); amend the wiring-suite requirement
  (the package pair joins the enforced descriptors).

## Impact

- New files: `.github/workflows/package.yml` (adapter only).
- Modified: `test/gates/test_github_adapter_wiring.py` (the new descriptor),
  `.github/workflows/build.yml` (the diagnostic-step removal only),
  `README.md`.
- Reused unchanged, byte for byte: `ci/run-docker-build.sh`, every
  `ci/gates/` module, every other wrapper and installer, `ci/load-contract.sh`,
  `ci/tool-images.env` (the buildah image is already pinned), the pnpm
  command surface, the GitLab adapter and its templates.
- Out of scope (explicitly not covered): the `secure` stage on GitHub (the
  next change, same pattern — CBOM, SBOM, VEX, signing, promotion); any
  change to the build wrapper or any gate module, verdict, or blocking
  policy; any repository secret or long-lived registry credential; any
  GitLab-side change; self-hosted or privileged-runner requirements beyond
  what the measured hosting form needs; product code, no API route (nothing
  BREAKING), no Dockerfile or migration change; no new tool, tool version,
  or image pin.
