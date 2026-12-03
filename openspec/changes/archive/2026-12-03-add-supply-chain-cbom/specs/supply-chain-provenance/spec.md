# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: SBOM and VEX are attached as attestations to the image digest`
- TO: `### Requirement: SBOM, VEX and CBOM are attached as attestations to the image digest`

## MODIFIED Requirements

### Requirement: SBOM, VEX and CBOM are attached as attestations to the image digest
Each of the four documents (SPDX SBOM, CycloneDX SBOM, OpenVEX, merged CBOM)
SHALL be attached to the image digest as a separate signed in-toto attestation.
The attestation bundle for each document SHALL be written under `reports/`,
SHALL be the attestation attached to the digest — the evidence published under
`reports/` is what the registry holds — and SHALL name both the predicate type
of that document and the image digest, so a consumer can link every document
to the exact manifest that was scanned and promoted; the bundle's signature
SHALL be verifiable with the published public key. A document whose
attestation could not be created, attached, or stored SHALL fail the step.

#### Scenario: One attestation per document
- **WHEN** the supply-chain step succeeds for image digest `sha256:<64 hex>`
- **THEN** four attestation bundles exist under `reports/`, one per document (SPDX SBOM, CycloneDX SBOM, OpenVEX, merged CBOM), each naming its document's predicate type and the digest `sha256:<64 hex>`

#### Scenario: Attestation failure blocks
- **WHEN** the attestation for one document cannot be created or stored
- **THEN** the step exits non-zero, names that document, and no later attestation is reported as successful evidence

#### Scenario: No attestation for an unnamed digest
- **WHEN** any attestation bundle is inspected
- **THEN** it names the digest recorded by the image build and never a tag or a different digest

#### Scenario: The CBOM attestation links the document to the digest
- **WHEN** the CBOM attestation bundle is inspected
- **THEN** its in-toto payload names the image digest and the CBOM predicate type, carrying the digest linkage for a document that names no image reference of its own

### Requirement: Supply-chain failure blocks the pipeline and promotion

A missing document, a failed CBOM generation (a missing, unreadable, or invalid
CBOM document), a failed attestation, a failed signature, a failed
verification, or a blocking matcher verdict (a CRITICAL or HIGH finding no
committed statement justifies) SHALL exit the supply-chain step non-zero,
which SHALL fail the pipeline and SHALL prevent the promotion from publishing
`<registry image path>:<commit SHA>`. Only the matcher pass carries a severity
threshold; every other pass either produces the complete signed evidence or it
fails. Whatever the step wrote SHALL be published even when it fails.

#### Scenario: Incomplete evidence blocks promotion
- **WHEN** the supply-chain step fails for any reason
- **THEN** the promotion job does not run, no `<commit SHA>` tag is published for that build, and the pipeline fails

#### Scenario: Complete evidence allows promotion
- **WHEN** the supply-chain step succeeds with the matcher verdict clean for the recorded digest
- **THEN** the promotion job runs and publishes the digest the supply-chain evidence describes

#### Scenario: A blocking verdict blocks the promotion
- **WHEN** the matcher pass exits on a CRITICAL or HIGH finding no committed statement justifies
- **THEN** the promotion job does not run, no `<commit SHA>` tag is published for that build, and the pipeline fails

#### Scenario: Failed step keeps its evidence
- **WHEN** the supply-chain step fails after writing some documents or bundles
- **THEN** whatever it wrote is available as pipeline artifacts for inspection

### Requirement: Published supply-chain evidence
A successful supply-chain step SHALL publish its SBOM documents, CBOM
documents, OpenVEX document, scan record, attestation bundles and public key as
pipeline artifacts, so a consumer can obtain, verify and inspect the evidence
of a published image without access to the pipeline logs.

#### Scenario: Evidence is retrievable after success
- **WHEN** the supply-chain step succeeds
- **THEN** the two SBOM documents, the native catalogue document
  (`reports/sbom.syft.json`), the three CBOM documents
  (`reports/cbom.repo.cdx.json`, `reports/cbom.image.cdx.json`,
  `reports/cbom.cdx.json`), the OpenVEX document, the scan record with the
  matcher's CycloneDX and SARIF reports, the four attestation bundles and
  `reports/cosign.pub` are available as artifacts of the same pipeline

#### Scenario: Evidence names its linkage
- **WHEN** a published attestation bundle is inspected
- **THEN** its in-toto payload names the image digest and the predicate type
  of its document, and its signature was produced by the key whose public
  half is published as `reports/cosign.pub`
