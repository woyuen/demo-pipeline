# Spec Delta

## ADDED Requirements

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
