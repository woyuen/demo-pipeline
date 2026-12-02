# Spec Delta

## MODIFIED Requirements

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

### Requirement: Supply-chain failure blocks the pipeline and promotion

A missing document, a failed attestation, a failed signature, a failed
verification, or a blocking matcher verdict (a CRITICAL or HIGH finding no
committed statement justifies) SHALL exit the supply-chain step non-zero, which
SHALL fail the pipeline and SHALL prevent the promotion from publishing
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

## REMOVED Requirements

### Requirement: A HIGH or CRITICAL finding the container scan did not report blocks the supply-chain step

**Reason**: The container scan is removed (the single-scanner decision of
2026-12-02). With one matcher there is no second advisory database to
cross-check, and the deliberate two-scanner divergence design is retired.

**Migration**: The matcher pass itself now carries the CRITICAL/HIGH verdict
(see `VEX is produced in OpenVEX`): a live blocking finding fails the
supply-chain step directly, and a VEX-suppressed finding keeps its non-finding
status through the committed `not_affected` statements the matcher applies.
