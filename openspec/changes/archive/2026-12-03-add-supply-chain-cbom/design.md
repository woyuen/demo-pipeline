# Design

## Context

The `secure` stage already produces the complete signed evidence set per staged
digest: Syft SBOM (SPDX + CycloneDX + native catalogue), Grype/VEX match with
the blocking severity verdict, and three Cosign in-toto attestations plus the
digest signature from one in-job ephemeral key pair. Every tool-executing gate
is a Python preparation (`ci/gates/`) plus a POSIX-sh execution wrapper
(`ci/run-*.sh`); the merged trivial pairs (image build, SBOM catalogue,
promotion) guard their trivial inputs in the wrapper, and every non-trivial
validation is Python on `PYTHON_IMAGE`. The CBOM joins this stage as evidence
with **no policy verdict** (user decisions 2026-12-02: generation now,
scanning later; the CBOM rides the SBOM/VEX attestation path, fourth
attestation in the sign job, transitively gating the promotion).

See `proposal.md` for motivation; `specs/supply-chain-cbom/spec.md` and
`specs/supply-chain-provenance/spec.md` for the required behavior.

## Goals / Non-Goals

**Goals:**

- One CBOM per build describing both shipped surfaces: the staged image
  (certificates, keys, secrets, OpenSSL configuration) and the repository
  source (JS/TS algorithm inventory, keystores, certificates), merged into a
  single CycloneDX 1.6 document.
- Fail-closed generation: a missing, empty, malformed, or schema-invalid
  document fails the pipeline; nothing in the *content* blocks.
- The CBOM becomes the fourth signed attestation on the digest and joins the
  promotion's evidence audit.
- Every new tool identity is pinned exactly like the existing ones.

**Non-Goals:**

- No cryptographic policy verdicts, ignore files, or VEX-style adjudication
  for crypto findings (future change; it will extend `supply-chain-cbom`).
- No in-document digest naming for the CBOM (deferred with the scanning
  change — see D6).
- No local-hook execution of the CBOM gates; like Syft, Grype, and Cosign they
  are CI-only heavy gates.
- No SPDX variant (CBOM is a CycloneDX construct), no format conversion, no
  CBOM service/registry integration.

## Decisions

### D1 — Tool selection: CBOMkit-theia (image) + cdxgen `cbom` (repo) + cyclonedx-cli (merge/validate)

The two scanners cover disjoint surfaces, which is why both are needed:

- **CBOMkit-theia** (PQCA/IBM Research, Go) scans container images for
  certificates, keys/secrets (gitleaks-based), OpenSSL configuration, and
  problematic CAs, emitting CycloneDX 1.6 on stdout. Its own README states it
  does **not** perform source scanning — exactly the image half. It pulls
  registry references through anchore/stereoscope (Syft's image library).
- **cdxgen v13 `cbom`** (OWASP CycloneDX Generator) does the source half:
  JavaScript/TypeScript source-level algorithm inventory (the atom analysis
  stack, native on musl, no JDK) plus Java keystores and certificates. The
  dedicated `cbom` alias ships CBOM-oriented defaults; the repo scan needs only
  the checkout.
- **cyclonedx-cli** performs `merge` (component union of the two documents)
  and `validate --fail-on-errors`, whose exit code is the CBOM chain's
  schema verdict.

**Rejected alternatives:** theia alone for both surfaces (no source
scanning); cdxgen alone (its image pass is a dependency catalogue, not a
cert/key/openssl asset scan); sonar-cryptography (a SonarQube plugin — an
enterprise platform, out of scale for this demo); Semgrep rules for crypto
(finds patterns, emits no CBOM); tracebom (dynamic tracing needs a running
workload — a different capability, not a build-time inventory).

### D2 — Distribution and pinning (the single source of identities)

| Tool | Form | Pin | Updated by |
|---|---|---|---|
| CBOMkit-theia | `CBOMKIT_THEIA_IMAGE = ghcr.io/cbomkit/cbomkit-theia:1.1.2@sha256:<64 hex>` in `ci/tool-images.env`, referenced as `$CBOMKIT_THEIA_IMAGE` in the adapter | tag + multi-arch index digest; the check-digests gate and the Semgrep pipeline-images rule enforce it. The image's entrypoint IS the tool (`/app/cbomkit-theia`, measured): the job clears the entrypoint (the skopeo pattern) and pins the tool path as `CBOMKIT_THEIA_BIN` — a job variable the wrapper consumes fail-closed | README "Refreshing a pinned image digest" (explicit reviewable change, re-runs every gate it feeds) |
| cdxgen `cbom` | standalone `cbom-linux-amd64-musl` release binary installed at job start by `ci/install-cbom.sh` | `CDXGEN_CBOM_VERSION=13.9.0` in `ci/tool-versions.list`; the installer verifies the download against the release's published `.sha256` sidecar, fetched fresh, never cached (the `install-syft.sh` pattern); release tarball cached by `TARBALL_CACHE_DIR`, version-keyed | bump the version, installer re-verifies |
| cyclonedx-cli | standalone self-contained `cyclonedx-linux-musl-x64` binary installed by `ci/install-cyclonedx-cli.sh` | `CYCLONEDX_CLI_VERSION=0.33.1` + `CYCLONEDX_CLI_SHA256=sha256:0095dcfeec6ea1a3f6598d8e0257d52903341d0df21a325fb1510aee7c6b30dd` (the v0.33.1 asset digest) in `ci/tool-versions.list`; the installer verifies the downloaded binary against the **committed** digest | bump version + digest together, an explicit reviewable change |

Theia's GitHub releases ship no binaries (source archives only), so the
digest-pinned image is its only pullable artifact. It is alpine-based with a
busybox shell, so the job runs the committed wrapper directly — the same
category as the Semgrep/Kingfisher/Trivy pinned images, not the shell-less
category the "uniform execution on the pinned base" requirement excludes.
cyclonedx-cli publishes no `.sha256` sidecar; the committed-digest check is
the equivalent integrity pin (stronger: reviewed in-repo, no runtime fetch).

cdxgen and cyclonedx-cli therefore run on `ALPINE_IMAGE` through installers,
exactly like Syft, Grype, and Cosign.

### D3 — Job graph and scheduling

```
pipeline start ── docker-build ──┬─ supply-chain-sbom ── vex-prepare ── vex ─┬─ sign-prepare ── sign ── docker-promote
             └─ cbom-repo ───────┴─ cbom-image ── cbom-merge-prepare ── cbom-merge ┘
```

- `cbom-repo` (`ALPINE_IMAGE`, installer + wrapper): `needs: []` — the source
  scan needs nothing but the checkout and starts at pipeline start, keeping it
  off the post-build critical path (the duration-optimization rule: cheap
  work runs early, `needs:` drives scheduling, not stages).
- `cbom-image` (`$CBOMKIT_THEIA_IMAGE`): `needs: [docker-build]` + dotenv —
  same position as `supply-chain-sbom`, pulls the staged digest.
- `cbom-merge-prepare` (`$PYTHON_IMAGE`): `needs: [cbom-repo, cbom-image]`,
  validates both documents, writes `reports/supply-chain-cbom.env`.
- `cbom-merge` (`ALPINE_IMAGE`, installer + wrapper): `needs:
  [cbom-merge-prepare]`, consumes the contract, publishes
  `reports/cbom.cdx.json`; artifacts `when: always`.
- `supply-chain-sign-prepare` gains `cbom-merge` in `needs`/`dependencies`,
  validates and re-publishes `reports/cbom.cdx.json` (documents travel to the
  driver through the preparation that validated them); `supply-chain-sign`
  and `docker-promote` keep their existing edges — the CBOM reaches the
  promotion transitively through sign, no new promotion dependency.
- All four new jobs sit in the `secure` stage (grouping only). Every job
  script is a single call into `ci/` (adapter-wiring tests enforce it); no
  flags, thresholds, or exit-code mapping live in the YAML.

Critical path: the CBOM image pass (pull + scan) runs beside the Syft
catalogue and Grype match; the merge and validation are seconds. The sign
job's new wait is bounded by the slower of the two parallel chains.

### D4 — The image pass: plumbing, and a verdict the tool will not carry

CBOMkit-theia **exits 0 even when it fails** (its command logs the error and
returns). The design therefore never trusts its exit code:

1. The wrapper `ci/run-cbom-image.sh` guards the trivial inputs exactly like
   `run-sbom.sh`: `IMAGE_DIGEST` present and a sha256 identity, registry
   variables present — naming what is missing.
2. Registry credentials reach theia through a job-local Docker config: the
   wrapper writes `{"auths":{"$CI_REGISTRY":{"username":"$CI_REGISTRY_USER",
   "password":"$CI_REGISTRY_PASSWORD"}}}` into a `mktemp -d` directory, points
   `DOCKER_CONFIG` at it for the single invocation, and removes it on exit
   (the `run-docker-promote.sh` authfile pattern: the password is never an
   argument, log line, contract value, or artifact). Theia pulls through
   stereoscope → go-containerregistry's default keychain, which reads
   `$DOCKER_CONFIG/config.json`.
3. The invocation is `cbomkit-theia image "$CI_REGISTRY_IMAGE@$IMAGE_DIGEST"`
   with stdout redirected to `reports/cbom.image.cdx.json` (its CBOM is a
   stdout document; logs go to stderr). The wrapper's own-job output check
   (permitted fresh-output check) fails closed when the file is missing or
   empty — theia's silent-failure mode.
4. The merge preparation then parses both documents (the non-trivial
   validation), and cyclonedx-cli validates the merged result. The chain's
   blocking verdict rides the preparation's exit code and the validator's
   `--fail-on-errors` exit code, not theia's.

The repo pass (`ci/run-cbom-repo.sh`) composes its own trivial argv
(`cbom -o reports/cbom.repo.cdx.json --spec-version 1.6 .` — spec-version
pinned to 1.6 because theia emits 1.6 only and the merge normalizes to 1.6);
cdxgen's own non-zero exit is trustworthy, and the wrapper adds the same
output-presence guard.

Theia scans the squashed top layer of the image (its documented behavior) —
the CBOM describes what the image ships at runtime, not the build's
intermediate layers. Theia writes its auto-created config under the job
container's `$HOME` — ephemeral, never published.

### D5 — The merge gate: preparation contract, merge semantics, verdict

`PYTHONPATH=ci python3 -m gates.supply_chain cbom` (new subcommand beside
`vex`/`sign`) validates: both documents exist and are non-empty, parse as
JSON, declare `bomFormat` CycloneDX, and carry `specVersion` 1.6 — failing
closed naming the offending file. It then **merges them itself** — the
stdlib component union: the repository document first (its metadata subject
is the project; the image document has no metadata component), the image
document's components deduplicated by identity (bom-ref, else
name@version) after it — writing `reports/cbom.cdx.json` (measured
amendment, 2026-12-02: `cyclonedx-cli` v0.33.1 `merge`, the newest release,
injects `"state": "null"` strings and `"size": 0` fields into
relatedCryptoMaterialProperties and turns valid input documents into
schema-invalid output, reproducible on a single input; the merge is
therefore gate logic in stdlib Python, per the repo's rule — report
processing lives in `ci/gates/` — and cyclonedx-cli stays as the
**validator** only). It writes `reports/supply-chain-cbom.env` with the
execution argv as single-line `KEY=VALUE` data (never sourced, never
secret):

- `CBOM_VALIDATE_ARGS=--input-file reports/cbom.cdx.json --input-version
  v1_6 --fail-on-errors`.

`ci/run-cbom-merge.sh` word-splits exactly that value, runs validate, and
guards its own outputs (missing/empty `reports/cbom.cdx.json` fails
closed). The validation exit code is the schema verdict — the only
verdict in the chain, and a *format* verdict, not a content policy.
Deferred alternative: when a cyclonedx-cli release fixes the merge
serialization, the tool's merge can be restored behind the same contract
(a one-preparation-change review).

Non-empty means a non-empty document: an image with no cryptographic assets
yields a sparse but valid CBOM, and that is a finding (or its absence), never
a generation failure.

### D6 — The fourth attestation and the digest linkage

- `supply-chain-sign-prepare` adds `cbom-merge` to its `needs`/`dependencies`,
  validates `reports/cbom.cdx.json` with the same checks as the merge
  preparation, and re-publishes it through its own artifacts — the driver
  attests exactly what the preparation validated.
- `ci/run-sign.sh` gains one line:
  `attest_doc reports/cbom.cdx.json https://cyclonedx.org/capabilities/cbom cbom`
  → `reports/cosign-cbom.bundle.json`. The full URI is deliberate: cosign
  fetches attestations **by predicate type**, and the SBOM already owns the
  `cyclonedx` shorthand — a second attestation with that type would make the
  per-type bundle fetch ambiguous. One key pair, one `cosign.pub`, unchanged
  driver hygiene (the existing spdxjson representative offline verification
  stays as-is; each bundle is fetch-validated as a DSSE envelope in-job).
- `ci/run-docker-promote.sh` grows its evidence audit by
  `reports/cbom.cdx.json` (traveling through the sign preparation's
  artifacts) and `reports/cosign-cbom.bundle.json` (traveling through the sign
  job's). The intermediate `cbom.repo`/`cbom.image` documents are not audited
  there: their consumer is the merge preparation, which already fails closed
  on them — the "no standalone validate job" rule. They remain published
  pipeline artifacts.
- **Digest linkage:** theia's document names no image (verified in its
  source: metadata carries timestamp, serial number, and tools only), and
  cdxgen names the project, not the digest. The CBOM's link to the staged
  digest is therefore carried by the image pass's input (the recorded digest,
  guarded as a sha256 identity) and by the attestation bundle, whose in-toto
  payload names the digest and the CBOM predicate type — the same consumer
  linkage the SBOM bundles provide. The alternative — seeding theia with a
  `--bom` document whose metadata component names the digest, generated by a
  Python preparation — is **deferred** to the scanning change, where a CBOM
  consumer actually needs in-document naming; it would add a second
  preparation job for no current consumer.

### D7 — Test design (hermetic, offline, deterministic)

All new tests live at the gate-logic level under `test/gates/` (pytest through
`pnpm test:py`) — the unit level of the pipeline product: the wrappers and
preparations *are* the logic, and their observable contracts (exit codes,
files written, messages naming what is missing) are asserted directly against
stub tools on `PATH`, fixture CBOM documents, and injected environment — no
network, no registry, no wall-clock. No Node.js test changes (no product code
is touched); no new e2e level — the CI pipeline itself is the integration
surface, observed once in a real run.

- `test_supply_cbom.py` — new: the three wrappers and the preparation.
  Deliberately bad samples per the tasks rule: missing/empty/non-JSON/wrong
  `specVersion` inputs (preparation exits non-zero naming the file), theia
  stub writing nothing (the image wrapper fails closed), stubbed merge and
  validate failures (exit codes propagate), the contract carrying the
  complete argv, the credential file never containing the password in an
  argument or log (asserted on the stub's recorded argv).
- `test_supply_sign.py` — extended: four validated documents, four bundles,
  the CBOM predicate URI, corrupted/missing CBOM fails the sign preparation,
  bundle fetch by type stays unambiguous.
- `test_docker_promote.py` — extended: the audit fails on a missing
  `reports/cbom.cdx.json` or `reports/cosign-cbom.bundle.json`.
- Installer tests — the corrupted-download scenarios already proven for the
  other installers, replayed for `install-cbom.sh` (bad `.sha256` sidecar)
  and `install-cyclonedx-cli.sh` (download not matching the committed
  digest).
- `test_adapter_wiring.py`, `test_entry_order.py`, `test_check_digests.py`,
  `test_residual_shell.py` — extended to cover the four new jobs, their
  edges, the new `$CBOMKIT_THEIA_IMAGE` entry, and the POSIX-sh shape of the
  new wrappers.

### D8 — Constraints this change deliberately does not touch

- **Adapter boundary:** provider-specific files remain `.gitlab-ci.yml` +
  `ci/templates/*.yml` (one new variable, four new job blocks, two extended
  blocks); everything else — gate modules, wrappers, installers, the two
  identity files (`ci/tool-images.env`, `ci/tool-versions.list`) — is
  provider-agnostic and reused byte-for-byte by any second adapter.
- **Local/CI image parity:** unchanged. Semgrep and Kingfisher keep consuming
  the same digests locally; the CBOM tools add no local gate (CI-only, like
  Syft/Grype/Cosign), so the parity story gains no moving part.
- **OIDC/keyless:** unchanged and still out of scope (the platform's token
  endpoint authenticates HTTP Basic only; the ephemeral in-job key pair
  remains the signing path). The CBOM chain introduces no new credential
  flow: theia's pull uses the same per-job `CI_REGISTRY_USER` /
  `CI_REGISTRY_PASSWORD` pair as the SBOM catalogue and the promotion.
- **Pinned base images:** `ALPINE_IMAGE`, `PYTHON_IMAGE`, `NODE_IMAGE`
  (Node 26.13.1) unchanged.

## Risks / Trade-offs

- [Theia exits 0 on failure] → the verdict never rides its exit code: the
  wrapper's output guard, the preparation's parsing, and the validator's
  `--fail-on-errors` form a three-step fail-closed chain (D4).
- [Stereoscope's default-keychain auth path is unproven against the GitLab
  registry until the first real run] → the wrapper names the failure mode
  ("could not fetch image") and the first pipeline run is the observed
  integration step; the credential plumbing mirrors the promotion's proven
  authfile pattern.
- [Two CycloneDX attestations on one digest could collide] → distinct full
  predicate-type URI per document (D6); fetch-by-type is asserted in tests.
- [The CBOM documents name no digest] → linkage by construction + attestation
  (D6); in-document naming deferred with a recorded alternative.
- [Theia scans the squashed top layer only] → matches "what the image ships
  at runtime"; accepted, documented.
- [~40–80 MB tool binaries downloaded per job] → the existing
  `TARBALL_CACHE_DIR`, version-keyed release cache absorbs it; identical to
  the Syft/Grype/Cosign installers.
- [Sign job waits on the CBOM chain] → the image pass runs parallel to the
  SBOM/VEX chain after the same `docker-build` edge; only the merge (seconds)
  is added to the sign path.
- [A clean image yields a near-empty CBOM] → that is evidence of absence, not
  a failure; only missing/invalid documents fail (D5).

## Migration Plan

One change, no persisted state, no schema, no product code. Landing the
commit activates the four jobs and the four-attestation evidence set on that
branch's pipelines; in-flight pipelines on other refs keep the old layout
(the evidence layout is frozen per pipeline run). Rollback = revert the
commit; the previous three-attestation set resumes with no cleanup.

## Open Questions

- Theia's default plugin set (certificates, javasecurity, secrets,
  opensslconf) is proposed as-is; if the first real run shows noise (e.g. the
  secrets plugin flagging fixture material), selecting plugins via the
  wrapper's `-p` flag is a local tuning decision with no spec impact.
- Whether the merged document should carry `metadata.tools` entries naming
  the merge tool (cyclonedx-cli does not add them) is cosmetic and safely
  deferred.
