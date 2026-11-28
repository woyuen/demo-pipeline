# Proposal

## Why

The pipeline already builds, scans and promotes an image by digest, but it
proves nothing about *what is inside* that image or *who vouches for it*: the
`supply-chain` job is declared and never scheduled. Without a signed SBOM and
VEX attached to the digest, a consumer of `<registry image path>:<commit SHA>`
cannot answer "which components does this image ship" or "which CVEs were
accepted, and why", and the promotion publishes an image that no signature
covers.

The SBOM is also the component inventory the Cyber Resilience Act requires of
a digital product's manufacturer, in a commonly used, machine-readable format:
SPDX and CycloneDX are both accepted.

## What Changes

- A new **`grype-db` prefetch job**, mirroring the existing Trivy prefetch: it
  downloads the Grype vulnerability database into a `grype-db` cache at most
  once per 18-hour window, applies no severity threshold, and fails the
  pipeline when the download fails. The matcher job never downloads a
  database itself.
- A new provider-agnostic supply-chain step that, against the scanned staging
  digest:
  - **Syft** generates the SBOM in both formats: `reports/sbom.spdx.json` (SPDX)
    and `reports/sbom.cdx.json` (CycloneDX).
  - **Grype** scans the same image with the committed VEX applied, using the
    prefetched database with updates disabled, and emits the scan record
    (`reports/grype.json`), its CycloneDX and SARIF reports of the same scan
    (`reports/grype.cdx.json`, `reports/grype.sarif`); the VEX published as
    `reports/vex.openvex.json` is the committed OpenVEX document itself,
    verified identical to it.
  - **Cosign** attaches each of the three documents as signed in-toto
    attestations to the image digest, and signs the image digest itself.
  - **Cosign** verifies the image signature and one attestation offline with
    the job's public key before declaring success.
- Cosign uses an **ephemeral key pair generated inside the job**: the private
  key never leaves the job, the public key and every signature/attestation
  bundle are published as pipeline artifacts (`reports/cosign.pub`,
  `reports/cosign-*.bundle.json`), so verification needs no network and no
  long-lived secret.
- The `supply-chain` job becomes real and runs only after `grype-db`
  succeeded: it consumes `reports/image.env` (the staging digest) and the
  `grype-db` cache, uses the per-job ephemeral registry credentials, and
  blocks the pipeline on a missing database, a missing document, a failed
  attestation, a failed signature or a failed verification.
- **BREAKING** (pipeline gate order): `docker-promote` no longer runs after the
  container scan alone. Promotion becomes the last job and requires the
  container scan **and** the supply-chain job to have succeeded, so nothing is
  published under `<commit SHA>` unless the signed SBOM and VEX exist for that
  digest. The supply-chain vex job additionally blocks on a divergence: a
  HIGH/CRITICAL finding the container scan did not report.
- The Syft, Grype and Cosign images are pinned as tag plus sha256 digest in
  `ci/tool-images.env`, exposed once as root variables and enforced by
  `ci/check-digests.sh`. The DAST job stays declared and inert.
- The deferred-stage requirement is replaced: DAST remains the only deferred
  job, and the supply-chain tools are now pinned instead of excluded.

### Tools and the artifact each one produces

| Tool / job | Artifact produced |
| ---------- | ----------------- |
| Grype (prefetch job) | the `grype-db` cache; no artifact, no threshold |
| Syft | `reports/sbom.spdx.json`, `reports/sbom.cdx.json` |
| Grype (supply-chain job) | `reports/vex.openvex.json` (OpenVEX), `reports/grype.json` (scan record), `reports/grype.cdx.json` (CycloneDX), `reports/grype.sarif` (SARIF) |
| Cosign | `reports/cosign.pub`, `reports/cosign-<document>.bundle.json`, the image signature and its attestations, plus the verification verdict |

## Capabilities

### New Capabilities

- `supply-chain-database`: the Grype vulnerability-database prefetch — its
  18-hour window, the shared cache, the prohibition on downloads inside the
  matcher, and its fail-closed behaviour.
- `supply-chain-provenance`: generating the SBOM in SPDX and CycloneDX,
  producing the VEX in OpenVEX, attaching them as signed Cosign attestations to
  the image digest, signing the digest, verifying offline, and gating the
  promotion on the result.

### Modified Capabilities

- `build-toolchain`: the promotion workflow (promotion is now gated on the
  supply-chain job), the pinned image source and digest guard (Syft, Grype and
  Cosign entries), the ordered-stage requirement (a new prefetch job in the
  checks stage), and the deferred-stage requirement (only DAST stays
  deferred).

## Out of scope

- DAST: the `dast` job stays declared and never scheduled; the ZAP image is not
  pinned.
- CycloneDX VEX: not produced. Measured on the pinned Grype 0.122.1: its
  CycloneDX output (standard and the deprecated embedded-VEX variants)
  carries the findings with no `analysis` states, and it has no OpenVEX
  output format; no mainstream tool derives a VEX from a Grype scan record,
  so a hand-written transformation would be the only path and is rejected.
  The VEX is published in OpenVEX — the committed document, the format both
  the matcher and the container scan consume — and the matcher publishes its
  CycloneDX and SARIF reports as scanner evidence. The SBOM is the document
  published in both CRA-recognised formats.
- Cosign keyless signing through GitLab OIDC (Fulcio/Rekor): rejected in this
  change in favour of a per-job ephemeral key pair, so no project-level OIDC
  configuration or public transparency log is involved.
- Signing framework (in-toto attestations beyond the SBOM and VEX documents)
  and build-provenance attestations.
- Image mirroring, admission control, or verifying signatures at deploy time.
- Re-gating vulnerabilities in the supply-chain job: the CRITICAL/HIGH
  verdict stays with the container scan. The supply-chain step produces
  evidence only and carries no severity threshold of its own, and
  `grype-db` applies no threshold of its own — the single exception, decided
  in flight (2026-11-28), is the divergence gate: a HIGH/CRITICAL finding
  the container scan did not report at all blocks the supply-chain job.
- Registry-side retention, garbage collection, or SBOM storage outside the
  pipeline artifacts.
- No public API route changes.
