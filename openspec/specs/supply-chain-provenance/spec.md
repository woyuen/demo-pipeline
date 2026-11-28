# supply-chain-provenance Specification

## Purpose

Makes every published image self-describing and verifiable: the SBOM and VEX of
the scanned image digest are produced in the required formats, attached as
signed attestations, the digest is signed, and the promotion is gated on a
successful offline verification.

## Requirements

### Requirement: SBOM is produced in both SPDX and CycloneDX
The supply-chain step SHALL inspect the staged image by digest, as stored in
the registry, with a catalogue tool and SHALL write an SBOM in SPDX
(`reports/sbom.spdx.json`), an SBOM in CycloneDX (`reports/sbom.cdx.json`),
and the catalogue tool's native document (`reports/sbom.syft.json`), all
describing the same image digest. Each
artifact SHALL declare its own format, and the step SHALL fail closed rather
than continue when either SBOM document is missing or empty.

#### Scenario: Both SBOM formats describe the scanned digest
- **WHEN** the supply-chain step runs for a staged image whose digest is `sha256:<64 hex>`
- **THEN** it exits 0, `reports/sbom.spdx.json` declares the SPDX format and `reports/sbom.cdx.json` declares the CycloneDX format, and both name the image under `sha256:<64 hex>`

#### Scenario: Both SBOMs describe the same component set
- **WHEN** both SBOM documents of a successful run are compared at the
  package-URL level
- **THEN** every CycloneDX component package URL is present in the SPDX
  document, and every SPDX package URL outside that set is the described
  image's own `pkg:oci/` identity (the measured Syft encoder difference:
  CycloneDX carries purl-shaped bom-refs with a `package-id` qualifier and
  deb source packages without an SPDX purl, and SPDX describes the image
  itself)

#### Scenario: The matcher consumes the catalogue of the staged digest
- **WHEN** the vulnerability matcher runs
- **THEN** it consumes `reports/sbom.syft.json` — the catalogue the SBOM
  pass produced from the staged digest, validated to name the recorded
  digest — and contacts no registry

#### Scenario: Missing SBOM format blocks
- **WHEN** the catalogue produces no CycloneDX document
- **THEN** the step exits non-zero, names the missing document, and attaches no attestation

#### Scenario: The target is the staged digest, not a tag
- **WHEN** the supply-chain step resolves its input image
- **THEN** it uses the digest recorded by the image build (`reports/image.env`), never a tag and never a rebuilt image

### Requirement: VEX is produced in OpenVEX
The supply-chain step SHALL run a vulnerability matcher over the catalogue of
the same image digest (the document the SBOM pass produced, validated to
name the recorded digest) with the committed VEX statements applied and
SHALL publish the VEX in OpenVEX (`reports/vex.openvex.json`) — the
committed statements in force for this build, verified identical to the
committed input — beside the scan record that proves the matcher ran
(`reports/grype.json`) and the matcher's own CycloneDX and SARIF reports of
the same scan (`reports/grype.cdx.json`, `reports/grype.sarif`). Every
committed statement SHALL keep its status and justification in the VEX. No
format conversion SHALL be performed.

#### Scenario: Committed statements survive into the VEX
- **WHEN** the supply-chain step runs with the committed statements present
- **THEN** `reports/vex.openvex.json` declares the OpenVEX context and every
  committed statement appears with the same status and justification as in
  the committed input

#### Scenario: The matcher's reports are published beside the scan record
- **WHEN** the matcher pass succeeds
- **THEN** `reports/grype.cdx.json` declares the CycloneDX format and
  `reports/grype.sarif` declares SARIF, both describing the same scan of
  the staged digest

#### Scenario: OpenVEX is the only VEX format
- **WHEN** the supply-chain artifacts are inspected
- **THEN** the VEX is published only as `reports/vex.openvex.json`; no
  CycloneDX VEX document (a document carrying vulnerability analysis
  states) is produced — the matcher's CycloneDX and SARIF reports are
  vulnerability reports without analysis states — and no format conversion
  step is performed

#### Scenario: The matcher applies the same VEX input
- **WHEN** the matcher runs
- **THEN** it receives the committed VEX statements as its input, so the VEX it publishes cannot contradict the statements the container scan filters on

### Requirement: VEX production fails closed
The supply-chain step SHALL exit non-zero, naming the missing input or
database, when the committed VEX statements are absent or unreadable or when
the prefetched database is missing. It SHALL NOT publish an empty-but-valid
VEX or a VEX claimed as complete when no scan record could be derived.

#### Scenario: Missing VEX input fails closed
- **WHEN** the committed VEX input does not exist or cannot be read
- **THEN** the step exits non-zero naming the missing input and writes no VEX artifact

#### Scenario: Missing database fails closed
- **WHEN** the matcher starts with no prefetched database in its cache location
- **THEN** the step exits non-zero naming the missing database and writes no VEX artifact

#### Scenario: No observed match fails closed
- **WHEN** the matcher produces no scan record
- **THEN** the step exits non-zero instead of publishing a VEX derived from nothing

### Requirement: SBOM and VEX are attached as attestations to the image digest
Each of the three documents (SPDX SBOM, CycloneDX SBOM, OpenVEX) SHALL be
attached to the image digest as a separate signed in-toto attestation. The
attestation bundle for each document SHALL be written under `reports/`, SHALL
be the attestation attached to the digest — the evidence published under
`reports/` is what the registry holds — and SHALL name both the predicate type
of that document and the image digest, so a consumer can link every document
to the exact manifest that was scanned and promoted; the bundle's signature
SHALL be verifiable with the published public key. A document whose
attestation could not be created, attached, or stored SHALL fail the step.

#### Scenario: One attestation per document
- **WHEN** the supply-chain step succeeds for image digest `sha256:<64 hex>`
- **THEN** three attestation bundles exist under `reports/`, one per document (SPDX SBOM, CycloneDX SBOM, OpenVEX), each naming its document's predicate type and the digest `sha256:<64 hex>`

#### Scenario: Attestation failure blocks
- **WHEN** the attestation for one document cannot be created or stored
- **THEN** the step exits non-zero, names that document, and no later attestation is reported as successful evidence

#### Scenario: No attestation for an unnamed digest
- **WHEN** any attestation bundle is inspected
- **THEN** it names the digest recorded by the image build and never a tag or a different digest

### Requirement: The image digest is signed and verified
The supply-chain step SHALL sign the image digest and SHALL verify the
signature offline before reporting success. The signing key pair SHALL be
generated inside the step; the private key SHALL never be written to an
artifact, a log line, or the workspace after signing, and the public key SHALL
be published for verification. A signature that fails verification SHALL fail
the step.

#### Scenario: Signature verifies with the published public key
- **WHEN** the supply-chain step succeeds
- **THEN** the image signature verifies with `reports/cosign.pub` for the recorded digest and the verification reports success

#### Scenario: Tampered digest fails verification
- **WHEN** verification runs against a digest other than the one signed
- **THEN** verification exits non-zero and the step reports a failure rather than success

#### Scenario: Private key appears in no artifact or log
- **WHEN** the step runs with the generated key pair
- **THEN** the private key value appears in no command argument, log line, or published artifact, and only the public key is published

#### Scenario: Key generation failure fails closed
- **WHEN** the key pair cannot be generated
- **THEN** the step exits non-zero before signing anything and attaches no signature

### Requirement: A HIGH or CRITICAL finding the container scan did not report blocks the supply-chain step
The supply-chain step SHALL cross-check the matcher's HIGH and CRITICAL
findings against the container scan's report: a finding the container scan
did not report at all means a gap in one of the two advisory databases and
SHALL fail the supply-chain step, naming the finding, which SHALL fail the
pipeline and prevent the promotion. Identifiers SHALL reconcile across
aliases: a finding counts as reported when its primary identifier or any of
its related identifiers (CVE, GHSA) appears in the container scan's report.
Findings the container scan reported SHALL NOT be re-gated: their
CRITICAL/HIGH verdict stays with the container scan. A finding the
committed VEX suppresses is not a finding for this cross-check: a
not_affected statement the matcher applies adjudicates the vulnerability,
SHALL NOT block, and each finding SHALL be judged on its own identifiers
only. The container scan's report SHALL be a required input; a missing
report SHALL fail the step closed.

#### Scenario: Divergence blocks
- **WHEN** the matcher reports a HIGH or CRITICAL finding whose identifiers
  appear nowhere in the container scan's report
- **THEN** the supply-chain step exits non-zero naming the finding, the
  pipeline fails, and no `<commit SHA>` tag is published

#### Scenario: Reported findings are not re-gated
- **WHEN** the matcher reports a HIGH or CRITICAL finding the container scan
  also reported
- **THEN** the supply-chain step succeeds: the CRITICAL/HIGH verdict and its
  VEX governance stay with the container scan

#### Scenario: A VEX-suppressed finding is not a finding
- **WHEN** the matcher's only HIGH or CRITICAL occurrence of a vulnerability
  is suppressed by the committed VEX (a not_affected statement the matcher
  applies) and the container scan does not report the vulnerability
- **THEN** the supply-chain step succeeds: the VEX statement is the
  adjudication record for that vulnerability and no divergence exists

#### Scenario: Identifiers reconcile across aliases
- **WHEN** the matcher's primary identifier differs from the identifier the
  container scan reported, but a related identifier of the same finding
  matches it
- **THEN** the finding counts as reported and does not block

#### Scenario: A missing container scan report fails closed
- **WHEN** the container scan's report is absent or unreadable
- **THEN** the supply-chain step exits non-zero naming the missing report
  and publishes no VEX artifact claimed as complete

### Requirement: Supply-chain failure blocks the pipeline and promotion
A missing document, a failed attestation, a failed signature, a failed
verification, or a HIGH or CRITICAL finding the container scan did not
report SHALL exit the supply-chain step non-zero, which SHALL fail the
pipeline and SHALL prevent the promotion from publishing `<registry image
path>:<commit SHA>`. Beyond that divergence check the step carries no
severity threshold of its own: it either produces the complete signed
evidence or it fails. Whatever the
step wrote SHALL be published even when it fails.

#### Scenario: Incomplete evidence blocks promotion
- **WHEN** the supply-chain step fails for any reason
- **THEN** the promotion job does not run, no `<commit SHA>` tag is published for that build, and the pipeline fails

#### Scenario: Complete evidence allows promotion
- **WHEN** the container scan and the supply-chain step both succeed for the same digest
- **THEN** the promotion job runs and publishes the digest the scan and the supply-chain evidence describe

#### Scenario: Failed step keeps its evidence
- **WHEN** the supply-chain step fails after writing some documents or bundles
- **THEN** whatever it wrote is available as pipeline artifacts for inspection

### Requirement: Published supply-chain evidence
A successful supply-chain step SHALL publish its SBOM documents, OpenVEX
document, scan record, attestation bundles and public key as pipeline
artifacts, so a consumer can obtain, verify and inspect the evidence of a
published image without access to the pipeline logs.

#### Scenario: Evidence is retrievable after success
- **WHEN** the supply-chain step succeeds
- **THEN** the two SBOM documents, the native catalogue document
  (`reports/sbom.syft.json`), the OpenVEX document, the scan record with the
  matcher's CycloneDX and SARIF reports, the three attestation bundles and
  `reports/cosign.pub` are available as artifacts of the same pipeline

#### Scenario: Evidence names its linkage
- **WHEN** a published attestation bundle is inspected
- **THEN** its in-toto payload names the image digest and the predicate type
  of its document, and its signature was produced by the key whose public
  half is published as `reports/cosign.pub`
