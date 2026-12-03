# Proposal

## Why

The pipeline proves what it ships — SBOM, VEX, signature, attestations — but says
nothing about *cryptography*: which algorithms, keys, and certificates are embedded
in the image and used by the source. A Cryptography Bill of Materials (CBOM) is
the CycloneDX 1.6 document for exactly that inventory, and it is the prerequisite
for any later crypto-policy gate (weak hashes, small RSA keys, expired
certificates). We generate it now, without scanning it yet, so the evidence
surface is complete before the verdict arrives.

## What Changes

- Four new jobs in the `secure` stage, following the existing
  preparation/execution contract:
  - `cbom-repo` — cdxgen v13 `cbom` (standalone musl binary, checksum-verified
    release) catalogues the cryptographic assets of the repository source
    (JS/TS algorithm inventory, keystores, certificates) into
    `reports/cbom.repo.cdx.json`; it needs no upstream job and starts at
    pipeline start.
  - `cbom-image` — CBOMkit-theia (digest-pinned `ghcr.io/cbomkit/cbomkit-theia`
    image) scans the **staged image by digest** from the registry, with the
    per-job registry credentials, into `reports/cbom.image.cdx.json`. Theia
    exits 0 even on failure, so the wrapper fails closed on a missing or empty
    document.
  - `cbom-merge-prepare` — Python preparation on `PYTHON_IMAGE` (new `cbom`
    subcommand of the supply-chain gate module) that validates both documents
    (CycloneDX format identity, specVersion 1.6, non-empty content) and writes
    the contract dotenv carrying the complete merge/validate argv.
  - `cbom-merge` — the merged document `reports/cbom.cdx.json` is written
    by the preparation itself (stdlib component union: cyclonedx-cli v0.33.1
    merge is measured to inject schema-invalid `"state": "null"` strings
    into valid inputs, with no upstream fix — the merge is gate logic), and
    the execution pass validates the merged document with cyclonedx-cli
    (`validate --fail-on-errors` carries the blocking schema verdict).
- The CBOM joins the signed evidence set: the sign preparation validates four
  documents (it re-publishes `reports/cbom.cdx.json` through its artifacts) and
  the sign job attaches a fourth in-toto attestation bundle
  (`reports/cosign-cbom.bundle.json`) to the image digest — same ephemeral key
  pair, same `reports/cosign.pub`, user decision 2026-12-02.
- The promotion's in-job evidence audit grows by the CBOM document and its
  attestation bundle. A failed CBOM generation therefore blocks the promotion
  transitively through the sign gate (fail-closed, as for the SBOM and VEX);
  no separate promotion dependency is added.
- New pinned tool identities: `CBOMKIT_THEIA_IMAGE` in `ci/tool-images.env`
  (validated by the check-digests gate and the Semgrep image rule);
  `CDXGEN_CBOM_VERSION` and `CYCLONEDX_CLI_VERSION` + `CYCLONEDX_CLI_SHA256`
  in `ci/tool-versions.list`, installed at job start by new checksum-verified
  installers.
- Hermetic pytest coverage for every new guard and preparation (stub tools on
  `PATH`, fixture CBOM documents), including deliberately bad samples
  (missing, empty, non-CycloneDX, wrong specVersion documents) and the
  theia-outputs-nothing failure mode.

No product code, route, or payload changes. No **BREAKING** changes.

## Capabilities

### New Capabilities
- `supply-chain-cbom`: production of the CBOM evidence — the image pass over
  the staged digest, the repository pass over the source, their merge into one
  CycloneDX 1.6 document, the no-policy-verdict contract (nothing in the CBOM
  blocks; a failed generation does), and the publication of all three
  documents as artifacts even on failure. The later scanning change will add
  its verdict requirements to this same capability.

### Modified Capabilities
- `supply-chain-provenance`: the attestation requirement grows from three
  documents to four (the CBOM becomes a signed in-toto attestation linked to
  the image digest); the failure requirement adds a failed CBOM generation to
  the blocking set; the published-evidence requirement adds the three CBOM
  documents and the fourth attestation bundle.

## Impact

- `ci/gates/supply_chain.py` — new `cbom` preparation subcommand; `sign`
  subcommand validates a fourth document.
- `ci/run-cbom-repo.sh`, `ci/run-cbom-image.sh`, `ci/run-cbom-merge.sh` — new
  execution wrappers (POSIX sh, trivial fail-closed guards only).
- `ci/install-cbom.sh`, `ci/install-cyclonedx-cli.sh` — new checksum-verified
  release installers.
- `ci/tool-images.env`, `.gitlab-ci.yml` — new digest-pinned
  `CBOMKIT_THEIA_IMAGE`.
- `ci/tool-versions.list` — cdxgen `cbom` and cyclonedx-cli versions (the
  latter with its committed sha256).
- `ci/templates/secure.yml` — four new jobs; `supply-chain-sign-prepare`,
  `supply-chain-sign`, and `docker-promote` extended.
- `ci/run-docker-promote.sh` — evidence audit list grows by
  `reports/cbom.cdx.json` and `reports/cosign-cbom.bundle.json`.
- `test/gates/` — new `test_supply_cbom.py`; extensions to
  `test_supply_sign.py`, `test_docker_promote.py`, `test_adapter_wiring.py`,
  `test_check_digests.py`, `test_entry_order.py`.
- README — evidence-set documentation.

## Out of Scope

- **No cryptographic policy verdicts.** Nothing found in the CBOM (MD5, SHA-1,
  DES, small RSA keys, expired or weak certificates) blocks the pipeline, and
  no adjudication document (a VEX- or ignore-file analogue for crypto) exists.
  Scanning the CBOM is a deliberate later change; this change only proves the
  document is generated, merged, and attached.
- **No in-document digest naming for the CBOM.** CBOMkit-theia writes only
  timestamp, serial number, and tool metadata (verified in its source); the
  CBOM's link to the staged digest is carried by the attestation bundle and by
  pipeline construction (the image pass consumes the recorded digest, never a
  tag). Seeding theia with a digest-naming BOM is recorded as a deferred
  alternative in design.
- **No local-hook execution of the CBOM gates.** Like Syft, Grype, and Cosign,
  the CBOM tools are heavy gates that run in CI only.
- **No SPDX variant of the CBOM** — CBOM is a CycloneDX 1.6 JSON construct;
  no format conversion is introduced.
- No Cosign keyless/OIDC changes, no new credentials, no registry-token flow
  changes, and no change to the product's API or behavior.
