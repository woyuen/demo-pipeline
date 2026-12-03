# supply-chain-cbom Specification

## Purpose

Produces the cryptographic bill of materials of what the pipeline ships: a CBOM
of the staged image digest, a CBOM of the repository source, and their merged
CycloneDX document — evidence with no policy verdicts.

## Requirements

### Requirement: CBOM of the staged image is produced

The supply-chain step SHALL catalogue the cryptographic assets of the staged
image — as stored in the registry, addressed by the digest the image build
recorded — into a CycloneDX 1.6 JSON document
(`reports/cbom.image.cdx.json`), and SHALL fail closed when the pass cannot
produce that document.

#### Scenario: The image pass consumes the recorded digest
- **WHEN** the image CBOM pass resolves its input image
- **THEN** it uses the digest recorded by the image build (`reports/image.env`), never a tag and never a rebuilt image, and it exits non-zero when the digest is missing or not a sha256 identity

#### Scenario: The document declares its format
- **WHEN** the image CBOM pass succeeds
- **THEN** `reports/cbom.image.cdx.json` declares the CycloneDX format and spec version 1.6

#### Scenario: A silent tool failure fails the pass
- **WHEN** the image catalogue tool writes no document (it logs its failure but exits zero)
- **THEN** the pass exits non-zero naming the missing document instead of publishing an empty one

#### Scenario: The registry credentials stay job-local
- **WHEN** the image CBOM pass authenticates to the registry
- **THEN** it uses the per-job registry user and password through a job-local credential file removed when the pass ends, and the password appears in no command argument, log line, contract, or artifact

#### Scenario: The digest linkage is by construction
- **WHEN** the image CBOM document and its job are inspected
- **THEN** the pass consumed the recorded digest, and the document's link to the staged digest is carried by the pass's input and by the attestation naming that digest (the CBOM attestation requirement of `supply-chain-provenance`), not by an in-document image reference

### Requirement: CBOM of the repository source is produced

The supply-chain step SHALL catalogue the cryptographic assets of the
repository source (algorithms used by the application code, keystores,
certificates) into a CycloneDX 1.6 JSON document
(`reports/cbom.repo.cdx.json`), from the checkout alone, and SHALL fail closed
when the pass cannot produce that document.

#### Scenario: The repository pass needs no upstream job
- **WHEN** the repository CBOM pass runs
- **THEN** it consumes only the repository checkout — no staged digest, no built image, no prefetched database — so it starts when the pipeline starts

#### Scenario: The document declares its format and subject
- **WHEN** the repository CBOM pass succeeds
- **THEN** `reports/cbom.repo.cdx.json` declares the CycloneDX format and spec version 1.6, and names the repository project as its subject

#### Scenario: A failed tool exit fails the pass
- **WHEN** the source catalogue tool exits non-zero or writes no document
- **THEN** the pass exits non-zero naming the missing document

### Requirement: The two CBOMs are merged into one validated document

A preparation SHALL validate both CBOM documents (each exists, is non-empty,
declares the CycloneDX format at spec version 1.6), SHALL write the merged
document `reports/cbom.cdx.json` as the component union of both inputs —
preserving the cryptographic assets of each — and SHALL write the contract
carrying the complete validation argv; the merge pass SHALL validate the
merged document, the validation exit code carrying the blocking verdict.

#### Scenario: The merged document carries both component sets
- **WHEN** the merge pass succeeds
- **THEN** `reports/cbom.cdx.json` declares the CycloneDX format and spec version 1.6 and contains the cryptographic-asset components of both input documents

#### Scenario: An invalid input blocks the merge
- **WHEN** either input document is missing, empty, not CycloneDX, or not spec version 1.6
- **THEN** the preparation exits non-zero naming that document and no merged CBOM is written

#### Scenario: An invalid merge blocks the pipeline
- **WHEN** the merged document fails its validation
- **THEN** the merge pass exits non-zero and the pipeline fails

#### Scenario: The contract carries the complete argv
- **WHEN** the preparation succeeds
- **THEN** the contract is a dotenv artifact whose values carry the complete validation arguments the execution job invokes, and that job holds no tool flags of its own

### Requirement: CBOM generation applies no crypto policy verdict

The CBOM is evidence, not a gate over cryptographic content: no cryptographic
asset found in the image or the source SHALL block the pipeline, and no
adjudication document for crypto findings SHALL exist. A failed generation
(missing, unreadable, or invalid documents) SHALL block the pipeline.

#### Scenario: Deprecated and weak crypto report without blocking
- **WHEN** the merged CBOM lists a weak or deprecated algorithm (MD5, SHA-1, DES), a small key, or an expired or weak certificate
- **THEN** the pipeline proceeds: the findings are evidence in `reports/cbom.cdx.json`, no crypto finding blocks, and no adjudication document for it exists (policy verdicts are a future change)

#### Scenario: A failed generation blocks
- **WHEN** any CBOM pass or its preparation fails
- **THEN** its job exits non-zero and the pipeline fails, which prevents the promotion through the signed-evidence requirements of `supply-chain-provenance`

### Requirement: CBOM evidence is published even on failure

Whatever the CBOM passes wrote SHALL be published as pipeline artifacts when
they fail; a successful chain SHALL publish the repository CBOM, the image
CBOM, and the merged CBOM.

#### Scenario: Evidence is retrievable after success
- **WHEN** the CBOM chain succeeds
- **THEN** `reports/cbom.repo.cdx.json`, `reports/cbom.image.cdx.json`, and `reports/cbom.cdx.json` are available as artifacts of the same pipeline

#### Scenario: A failed pass keeps its evidence
- **WHEN** a CBOM pass fails after writing a document
- **THEN** whatever it wrote is available as pipeline artifacts for inspection
