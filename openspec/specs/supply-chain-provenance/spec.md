# supply-chain-provenance Specification

## Purpose

Makes every published image self-describing and verifiable: the SBOM, VEX and
CBOM of the scanned image digest are produced in the required formats, attached
as signed attestations, the digest is signed, and the promotion is gated on a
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
the same image digest (the document the SBOM pass produced, validated to name
the recorded digest) with the committed VEX statements applied, carrying the
image blocking verdict: a CRITICAL or HIGH finding no committed statement
justifies SHALL fail the step, and MEDIUM and LOW findings SHALL be recorded
without blocking. It SHALL publish the VEX in OpenVEX
(`reports/vex.openvex.json`) — the committed statements in force for this
build, verified identical to the committed input — beside the scan record that
proves the matcher ran (`reports/grype.json`) and the matcher's own CycloneDX
and SARIF reports (`reports/grype.cdx.json`, `reports/grype.sarif`). Every
committed statement SHALL keep its status and justification in the VEX. No
format conversion SHALL be performed.

#### Scenario: Committed statements survive into the VEX
- **WHEN** the supply-chain step runs with the committed statements present
- **THEN** `reports/vex.openvex.json` declares the OpenVEX context and every committed statement appears with the same status and justification as in the committed input

#### Scenario: The matcher's reports are published beside the scan record
- **WHEN** the matcher pass runs
- **THEN** `reports/grype.cdx.json` declares the CycloneDX format and `reports/grype.sarif` declares SARIF, both describing the same scan of the staged digest

#### Scenario: OpenVEX is the only VEX format
- **WHEN** the supply-chain artifacts are inspected
- **THEN** the VEX is published only as `reports/vex.openvex.json`; no CycloneDX VEX document (a document carrying vulnerability analysis states) is produced — the matcher's CycloneDX and SARIF reports are vulnerability reports without analysis states — and no format conversion step is performed

#### Scenario: The matcher applies the same VEX input
- **WHEN** the matcher runs
- **THEN** it receives the committed VEX statements as its input, so the VEX it publishes cannot contradict the statements its own verdict filters on

#### Scenario: A blocking image finding fails the step
- **WHEN** the matcher reports a CRITICAL or HIGH finding of the image catalogue that no committed statement justifies
- **THEN** the step exits non-zero, the pipeline fails, and no `<commit SHA>` tag is published for that build

#### Scenario: Medium and low findings report without blocking
- **WHEN** the matcher reports only MEDIUM and LOW findings
- **THEN** the scan record carries them, the step continues toward signing, and the pipeline does not fail on them

#### Scenario: A VEX-suppressed finding is not a finding
- **WHEN** the matcher's only HIGH or CRITICAL occurrence of a vulnerability is suppressed by a committed `not_affected` statement
- **THEN** it is not a blocking finding: the statement is the adjudication record for that vulnerability and the step proceeds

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

### Requirement: The verification key is published to the registry
The promotion — the pipeline's only publisher — SHALL publish the audited
public key (`reports/cosign.pub`) into the same registry as an OCI artifact
linked to the promoted image digest, before the `<commit SHA>` tag is
published, and SHALL fail closed when the pushed key cannot be fetched back
and verified identical to the audited key. After the promotion, verification
of the registry's signature and attestations SHALL depend on no CI artifact.

#### Scenario: The key is retrievable from the registry
- **WHEN** the promotion succeeds for the staged digest `sha256:<64 hex>`
- **THEN** the registry holds an OCI artifact carrying the audited public key, linked to the digest `sha256:<64 hex>`, retrievable with registry credentials alone

#### Scenario: The fetched key must match the audited key
- **WHEN** the promotion fetches back the key artifact it just pushed
- **THEN** the fetched content is identical to the audited `reports/cosign.pub`, and a missing, empty, or differing fetch exits non-zero naming the mismatch

#### Scenario: A failed key publication blocks the promotion
- **WHEN** the key artifact cannot be pushed or verified
- **THEN** the promotion exits non-zero and no `<commit SHA>` tag is published for that build

#### Scenario: Verification outlives the CI artifacts
- **WHEN** the signing job's pipeline artifacts have expired
- **THEN** the registry's signature and attestations remain verifiable, the key artifact linked to the digest providing the public half of the signing key

#### Scenario: The key publication rides the promotion's credentials
- **WHEN** the key artifact is pushed
- **THEN** the push authenticates with the promotion job's ephemeral registry credentials and no other credential exists for it
