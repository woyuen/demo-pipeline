# Proposal

## Why

Every pipeline run stores all job artifacts at the platform's default retention
(~30 days on GitLab, 90 days on GitHub), and most of those bytes are pure
job-to-job transport: the dotenv contracts, the prefetched vulnerability
database, and — on GitLab, whose artifact model declares paths per job — the
copies a consuming preparation re-declares to move documents forward (the
merged CBOM alone is stored four times per pipeline). They have no durable
value, they are recomputable locally through the committed gate entry, and they
scale the storage bill with every run. Separately, the registry's attestations
are verifiable only with the signing job's public key, which is published only
as a CI artifact: once that artifact expires, nobody can verify the registry's
signed evidence anymore.

## What Changes

- **Transient artifacts expire on GitLab** — the seven artifact declarations
  that exist only for job-to-job transport (the four gate contract dotenv
  publications, the two transport bundles of `cbom-merge-prepare` and
  `supply-chain-sign-prepare`, and the `supply-chain-vex-prepare` contract)
  declare `expire_in: 1 hour`; every evidence artifact keeps the platform
  default.
- **Transient uploads declare a 1-day fallback on GitHub** — every transient
  named upload (the seven contract uploads and the pre-validation merged CBOM)
  declares `retention-days: 1`, the platform's minimum; the `grype-db`
  artifact already does.
- **A cleanup run prunes GitHub transients after completion** — a new workflow
  triggered by the completion (success or failure) of each of the four stage
  workflows deletes exactly the completed run's transient artifacts by name,
  minutes after the run ends; durable evidence — including a failing gate's
  reports — is never touched.
- **One committed classification source** — a single data file under `ci/`
  defines the transient set (GitHub upload names and their GitLab job
  counterparts); the cleanup consumes it and the wiring suites verify that both
  adapters and the cleanup list conform, so the two providers cannot drift.
- **The verification key moves to the registry** — the promotion (the
  pipeline's only publisher) pushes `reports/cosign.pub` into the same
  registry as an OCI artifact linked to the promoted digest, before the copy,
  using the already-pinned regctl and the job's ephemeral credentials, and
  verifies the push with a fresh-output check. The registry — not a CI
  artifact — becomes the durable source of the key that verifies its
  attestations.
- **Operator note documented** — the README recommends enabling GitLab's
  "keep artifacts from the most recent successful pipeline" project setting
  (the same operator-action pattern the auto-cancel setting already follows):
  history prunes itself while the last green pipeline stays browsable.

No product code, API route, gate verdict, or threshold changes. Nothing is
**BREAKING**.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: adds artifact retention requirements — transient
  artifacts expire at the provider's earliest safe window on both providers, a
  cleanup run prunes exactly the GitHub transient names after each stage
  workflow completes, and the classification lives in one committed source
  verified by the wiring suites.
- `supply-chain-provenance`: adds one requirement — the signing public key is
  published to the registry as an OCI artifact linked to the promoted digest,
  so verification of the registry's attestations depends on no CI artifact.

## Impact

- **GitLab adapter**: `ci/templates/check.yml`, `ci/templates/build.yml`,
  `ci/templates/secure.yml` — `expire_in` on the seven transient artifact
  blocks.
- **GitHub adapter**: `.github/workflows/check.yml`, `build.yml`, `secure.yml`
  — `retention-days: 1` on transient uploads; a new
  `.github/workflows/cleanup.yml` (workflow_run trigger, job-scoped
  `actions: write`, deletion through a committed `ci/` wrapper).
- **Provider-agnostic**: a new committed classification list under `ci/`
  (consumed by the cleanup wrapper); `ci/run-docker-promote.sh` gains the
  public-key push (regctl, with the fresh-output verification the promotion
  already applies to the retained digest).
- **Tests**: the hermetic wiring suites (`test/gates/test_adapter_wiring.py`,
  `test/gates/test_github_adapter_wiring.py`, a new cleanup wiring test) and
  `test/gates/test_docker_promote.py` (stubbed regctl) gain the conformance and
  fail-closed checks.
- **Docs**: README sections for the retention policy, the cleanup workflow,
  and the key publication; no new tool image (the cleanup runs on the hosted
  runner with the platform's own REST client, a tracking dependency documented
  like the PyYAML apk pin).

Out of scope: caches (the grype-db, tool-release, and pnpm caches — a
different mechanism with bounded keys); durable-evidence retention values (they
keep the platform default); pushing any further evidence to the registry (the
four supply-chain documents are already attached as signed attestations; a
full evidence bundle was considered and rejected — bytes would move to the
registry, not disappear, with a weak consumption model); failure evidence in
the registry (impossible by design — the promotion is the only publisher and
runs only on success); any change to gate verdicts or thresholds.
