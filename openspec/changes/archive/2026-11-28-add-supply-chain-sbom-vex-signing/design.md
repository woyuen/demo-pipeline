# Design

## Context

See `proposal.md` - Why. Constraints that shape the approach come from the
current pipeline:

- `ci/docker-build.sh` stages the image and records the registry-retained
  digest in `reports/image-digest.txt` and `reports/image.env`.
- `ci/container-scan.sh` already scans `<registry image path>@<IMAGE_DIGEST>`
  with the pinned Trivy image, reads `vex/openvex.json` through `--vex`
  (Trivy's only VEX format for image targets is OpenVEX), and applies the
  CRITICAL/HIGH verdict. `ci/docker-promote.sh` promotes by digest.
- Every gate is a provider-agnostic POSIX shell script under `ci/` with a job
  body in `ci/templates/`; images are pinned once in
  `ci/tool-images.env` and re-declared as root variables in `.gitlab-ci.yml`.
- Shell gates are tested by ShellSpec in `spec/*_spec.sh` with the external
  tool replaced by a stub on `PATH` - no network, no registry, no clock.
- `vex/openvex.json` is the committed source of VEX statements; `vexctl`
  (mise-pinned) already authors it.

## Goals / Non-Goals

**Goals**

- One new provider-agnostic script, one new job, one new promotion edge.
- Evidence produced for the *scanned digest*, addressed by digest, never by
  tag, so SBOM, VEX, attestations and the promoted image are provably one
  artifact.
- The SBOM comes from the CRA-recognised catalogue tool (Syft) in both
  CRA-recognised formats; the VEX is OpenVEX, the single format both the
  matcher and the container scan consume.
- Verification is offline and hermetic under test: stub Syft, Grype and Cosign
  on `PATH`, no transparency log, no OIDC.

**Non-Goals**

- CycloneDX VEX (see D2).
- DAST (ZAP) stays deferred.
- No deploy-time verification, admission control, or signature policy server.
- No general vulnerability re-gating: this step produces evidence, the
  CRITICAL/HIGH verdict stays with the container scan - the single exception
  is the measured divergence gate (D10).

## Decisions

### D1. Syft catalogues, in both CRA-recognised SBOM formats

The SBOM is produced by Syft from the digest as stored in the registry:

```
syft <registry image path>@<IMAGE_DIGEST> \
  -o spdx-json=reports/sbom.spdx.json \
  -o cyclonedx-json=reports/sbom.cdx.json
```

Syft catalogues once and writes both documents from the same inventory, so the
component sets cannot drift. It is the project's designated SBOM producer, and
the CRA requires the SBOM of a digital product in a commonly used,
machine-readable format, with SPDX and CycloneDX both accepted; producing both
removes the format question entirely.

Alternatives considered: Trivy for the SBOM (it can emit both formats, but it
is the verdict scanner - keeping the evidence producer separate from the
gate keeps each step single-purpose, and Syft is the catalogue that Grype is
built to consume); a single SBOM format only (rejected: the proposal's
contract is both formats).
### D2. Grype applies the committed statements; the published OpenVEX is the committed document

Grype runs over the same image digest with the committed statements applied and
writes the scan record:

```
grype <registry image path>@<IMAGE_DIGEST> --vex <committed openvex> \
  -o json=reports/grype.json
```

`reports/grype.json` is the evidence that the matcher ran against the digest
with the committed statements applied. The same pass publishes the matcher's
own CycloneDX and SARIF reports of the scan (`-o cyclonedx-json=reports/
grype.cdx.json -o sarif=reports/grype.sarif` — measured to work in one pass).
Measured on Grype 0.122.1, both reports carry the findings but **no VEX
analysis states** (`analysis` is absent/null, including in the deprecated
`embedded-cyclonedx-vex-json` format): they are vulnerability reports, not
VEX documents, and the committed statements name CVE ids while the matcher's
primary ids may be GHSA aliases — so the CycloneDX VEX the project context
originally imagined is not what these reports are. They are published as
scanner evidence beside the scan record.

The OpenVEX document is **published as the committed document itself**
(`vex/openvex.json` -> `reports/vex.openvex.json`), verified byte-identical
to it. Measured on Grype 0.122.1 (the pinned version): it has **no OpenVEX
output format** (`-o openvex=...` -> `unsupported output format "openvex"`,
supported formats are json/table/cyclonedx/cyclonedx-json/sarif/template),
its JSON output carries no trace of the applied VEX, and it **refuses
statement-less or timeless input documents** (`unable to cascade timestamp
from doc to timeless statement`). The original plan - Grype emitting the
OpenVEX next to the scan record - is therefore not implementable with real
tooling, and the converters that would derive a second document were already
rejected (no mainstream OpenVEX producer consumes a Grype scan record; a
hand-written transformation would be an unfounded implementation of the
standard). Publishing the applied document itself keeps a single source of
truth: the VEX the consumer sees is exactly what the matcher was given and
what the container scan filters on, with no conversion step (spec:
"no format conversion step is performed"). The committed statements carry
`timestamp` fields, which Grype requires; `vexctl`-authored statements gain
it at authoring time.

Alternatives considered:

- Deriving the OpenVEX from the Grype JSON output. Rejected: no tool
  consumes a Grype scan record and emits OpenVEX, and a hand-written
  transformation would be a second source of truth for the same statements.
- Emitting the deprecated `embedded-cyclonedx-vex-*` formats. Rejected:
  deprecated upstream, and the spec requires OpenVEX.

### D3. Single script, single job, fail-closed sequence

`ci/supply-chain.sh` runs one ordered sequence and exits non-zero at the
first failure:

```
1. validate inputs   IMAGE_DIGEST, CI_REGISTRY_IMAGE, registry creds,
                     VEX_FILE readable (vex/sign), GRYPE_DB_CACHE_DIR
                     holding a prefetched database (vex), the mode's tool
                     on PATH
2. SBOM              reports/sbom.spdx.json, reports/sbom.cdx.json,
                     reports/sbom.syft.json (the catalogue the matcher
                     consumes)
3. VEX               grype sbom:reports/sbom.syft.json (validated to name
                     the recorded digest) -> reports/grype.json,
                     reports/grype.cdx.json, reports/grype.sarif; the
                     committed OpenVEX is published and verified identical
4. validate docs     each file exists, non-empty, parses as JSON with its
                     expected top-level identity; both SBOMs name the digest;
                     the SBOM component sets agree at the purl-property
                     level; the published VEX equals the committed one
5. key pair          cosign generate-key-pair into $TMPDIR, publish
                     reports/cosign.pub
6. attest            one in-toto attestation per document (three), bundle
                     written to reports/cosign-<doc>.bundle.json
7. sign              the image digest
8. verify            cosign verify and verify-attestation (one predicate)
                     with reports/cosign.pub, offline
```

Splitting the sequence into several jobs was originally rejected in favour
of one job = one all-or-nothing verdict. The provider forced a revision: a
GitLab job gets exactly one `image:`, and the upstream tool images carry no
shell a GitLab job can run (measured on the pinned references: Syft is
built from scratch-style with its shell at `/busybox/sh` where the runner
probe never looks, Grype and Cosign are `distroless/static`). The user
decision (2026-11-28) is three sequential jobs — `supply-chain-sbom`,
`supply-chain-vex`, `supply-chain-sign` — chained with `needs:`: a failed
mode prevents every later job from starting, so no later attestation is
reported as successful evidence, and the pipeline verdict stays
all-or-nothing. The trade-offs accepted with that decision: each job
re-authenticates to the registry with its own ephemeral credentials, and
partial evidence stays published (spec: "Failed step keeps its evidence").

Wiring: the three job bodies live in `ci/templates/secure.yml`, each running
one mode of `ci/supply-chain.sh` (`sbom`, `vex`, `sign`) on the pinned
Alpine base with the tool installed at job start (D8). `supply-chain-vex`
pulls the `grype-db` cache with a pull-only policy and consumes it through
`GRYPE_DB_CACHE_DIR`; `supply-chain-sign` re-validates every document it
received before attesting. All three publish their evidence with `when:
always`. `ci/templates/deferred.yml` keeps only `dast`. `docker-promote`
gains `supply-chain-sign` in its `needs:` list, so nothing is published
under `<commit SHA>` unless the scan and the complete signed evidence
passed. The `grype-db` job body lands in `ci/templates/check.yml`, next to
`vuln-db`, on the same Alpine base with Grype installed the same way.

### D4. Ephemeral key pair, no long-lived secret

`cosign generate-key-pair` writes `cosign.key` (private) and `cosign.pub`.
The private key is written into the job's `$TMPDIR` under the existing `trap`
cleanup, exported through `COSIGN_PASSWORD` for the signing steps only, and
never published. Only `cosign.pub` is.

Consequence to accept and document: the signature is verifiable by whoever
holds the published public key of that pipeline; it cannot be verified
retroactively by a third party without that artifact. That is the honest
limitation of not using keyless signing; the README states it.

Refinement (pipeline run 2026-11-28, cosign 2.6.5 measured): `attest --bundle`
is gone — the flag no longer exists. The attestation is attached to the digest
as before, and the published bundle is that attached attestation itself,
fetched from the registry right after attachment
(`cosign download attestation --predicate-type <type>`): the evidence under
`reports/` is what the registry holds, never a second signing pass. The
fetched document is a one-line DSSE envelope (`payloadType`, base64 payload
naming the subject digest and the predicate type, `signatures`) whose cosign
`keyid` is empty — the public-key linkage is the published `reports/cosign.pub`
plus the registry-based `cosign verify-attestation --key` verdict, not a
verification-material field inside the bundle. A fetch that fails, or returns
an empty or foreign payload, fails the step naming the document. A second
`--no-upload` signing pass was rejected: its signature would differ from the
attached attestation, and the published evidence would no longer be what the
registry holds.

The same run measured the login contract: `cosign login` without a username
stores an auth entry whose decoded value has an empty username, and the
docker config parser rejects that entry at the first registry use
("invalid auth configuration file"). The step passes the per-job username as
login's documented flag — it is not a secret — and keeps the password on
standard input only.

Alternatives rejected: Cosign keyless through GitLab `id_tokens` (Fulcio/Rekor
or a self-hosted Sigstore instance) gives public transparency but needs
project-level OIDC configuration, an audience variable, and outbound access to
a transparency log from the sandbox; a committed or project-variable long-lived
key is forbidden by the no-committed-secret and ephemeral-credential rules.

### D5. Everything addresses the digest

Syft and Cosign receive `<registry image path>@<IMAGE_DIGEST>` directly, never
`:staging` - the same rule the container scan already follows. The matcher
consumes the catalogue the Syft pass produced from that digest
(`grype sbom:reports/sbom.syft.json`, validated to name the recorded digest
before the scan), so it addresses the digest transitively and contacts **no
registry at all** - measured against a real bearer-token registry, the env
credentials Syft honours did not reach Grype's registry client; consuming the
catalogue removes the registry, the credentials and the network from the
matcher entirely, and the catalogue-to-digest link is what the digest
validation guards. Registry credentials reach Syft through
`SYFT_REGISTRY_AUTH_USERNAME` / `SYFT_REGISTRY_AUTH_PASSWORD` and Cosign
through `cosign login --password-stdin`, never as arguments or log lines; the
password must never appear in an attestation detail or a log line either.

### D6. Grype's database gets its own prefetch job, modelled on `vuln-db`

The matcher must never download a database inside a gate, so Grype follows the
pattern already used for Trivy:

```
grype-db (checks stage)                 supply-chain (secure stage)
  ci/grype-db.sh                          needs: [docker-build, grype-db]
  GRYPE_DB_CACHE_DIR=.grypedb             GRYPE_DB_CACHE_DIR=.grypedb
  cache key grype-db, pull-push           cache key grype-db, pull only
  grype db update when the stamp          GRYPE_DB_AUTO_UPDATE=false
  is missing or older than 18 hours       (a download would fail the gate)
  no threshold, no artifact               fails closed on a missing database
```

The two databases are genuinely separate inputs: `ci/vuln-db.sh` prefetches
Trivy's database under `TRIVY_CACHE_DIR` for the scan, and Grype keeps its own
database and its own cache directory. Reusing the Trivy cache for Grype is not
possible - the formats are unrelated - so claiming `vuln-db` as a prerequisite
would have been wrong.

The prefetch job reuses the existing `grype-db` recipe rather than a new
mechanism: a stamp file, the same 18-hour window and the same stub-clock
ShellSpec technique as `ci/vuln-db.sh` and `spec/vuln_db_spec.sh`. Sharing the
script body with `ci/vuln-db.sh` was rejected: the two tools have different
CLIs, different cache layouts and different failure modes, and one script with
two branches would be harder to test than two small ones.

Alternatives considered: downloading inside the supply-chain job (rejected by
the user's decision and by the project's "the gate never downloads" rule); a
cache key invalidated on every Grype digest bump (rejected: a digest bump is a
reviewed change that re-runs every gate anyway).

### D7. Offline verification with the published key

`cosign verify` and `cosign verify-attestation` run with
`--key reports/cosign.pub` and `--insecure-ignore-tlog`: no OIDC identity
claims are involved because the key is local. Both must succeed; either
failure is the step's exit verdict. The verifier's transcript (the checks
and the payload dump) goes to standard output and is discarded: the pipeline
log carries the verdict and, on failure, the cause from standard error —
never the payload. A separate verification job was rejected:
it would need the public key artifact plus a second tool image pull to repeat
a check the signer can perform immediately.

### D8. Pinning

`ci/tool-images.env` pins `ALPINE_IMAGE` (tag + sha256 of the multi-arch
index) — the base of the `grype-db` and the three supply-chain jobs — and
the digest guard's required list enforces it. The Syft, Grype and Cosign
**versions** live in `ci/tool-versions.list` and are installed at job start
by `ci/install-syft.sh`, `ci/install-grype.sh` and `ci/install-cosign.sh`
(one modular script per tool): each downloads the release artifact from the
tool's GitHub release together with the release's published checksums file,
verifies the artifact's line with `sha256sum -c` before installing anything,
and extracts into `/usr/local/bin` using only the pinned base's busybox
`wget`/`tar` — no package is installed at runtime. This replaced the
original plan of pinning the three upstream tool images: they are measured
to carry no shell a GitLab job can run, Chainguard's free tier has no Syft
and only floating tags for Grype/Cosign, and the user decision
(2026-11-28) preferred checksum-verified release downloads on a pinned base
— provider-agnostic (the installers are plain POSIX scripts) and with one
version per tool. `.gitlab-ci.yml` declares `ALPINE_IMAGE` once as a root
variable, mirroring `ci/tool-images.env`. Refresh follows the existing
README procedure; a version bump in `ci/tool-versions.list` is the same
kind of explicit, reviewable change.

### D10. The divergence gate: block on a HIGH/CRITICAL the container scan did not report

Running two matchers is only worth blocking on where they disagree: the vex
mode cross-checks Grype's HIGH/CRITICAL findings against the container
scan's report (`TRIVY_SARIF`, the SARIF the container-scan job publishes)
and fails, naming the finding, when a finding's primary or related
identifiers (CVE, GHSA) appear nowhere in it. Findings the container scan
reported keep their verdict and VEX governance there — no severity threshold
of its own, no `--fail-on` (rejected: two matchers rate differently and the
committed VEX statements are authored against the container scan's
identifiers, so a `--fail-on` gate could block on findings the VEX cannot
cover). Measured facts the implementation is built on: Grype's JSON scan
record is a single-line document (split on the match-object boundaries to
walk the matches), its SARIF `ruleId` is a composite (`CVE-...-<package>`)
without related identifiers, and severities are capitalised (`High`,
`Critical`). The container scan's report is a required input of the vex
mode: a missing report fails closed. Wiring: `container-scan` joins the vex
job's `needs:` and `dependencies:`.

Refinement (pipeline run 2026-11-28): measured on the real Grype 0.122.1
record, a finding the committed VEX suppresses is not a match at all — the
vex-status `not_affected` moves it out of `matches` into the document's
`ignoredMatches` array, carrying `appliedIgnoreRules` with the VEX status.
The first walker version split the whole document on match-object
boundaries and counted suppressed findings as findings; worse, the
`matches` -> `ignoredMatches` array boundary (`}],"ignoredMatches":[{`) is
not a split point, so the first suppressed entry shared a line with the
last live match and inherited its reported verdict — CVE-2026-107494
passed through its neighbour's identifiers while CVE-2026-124709, alone on
its line, failed. No scanner disagreement existed: both scanners had
applied the same committed statements. The gate therefore judges live
matches only: the walker cuts the document at `"ignoredMatches"` before
splitting, and a finding the committed VEX suppresses leaves its scope —
the VEX statement is the adjudication record for that vulnerability.

Alternatives considered: a plain `--fail-on high` second verdict (rejected
above); reporting the divergence without blocking (rejected by the user's
decision: a report nobody reads stops nothing); reconciling through a
generic alias table (rejected: over-engineering — the reports carry the
related identifiers already); requiring the container scan to also report
VEX-suppressed findings (rejected: it would block on advisory-database
freshness instead of risk, and break the VEX workflow this change
establishes).

### D9. Test strategy
- ShellSpec (`spec/supply_chain_spec.sh`): a throwaway repo root built from a
  copy of `ci/` and `vex/`, stub `syft`, `grype` and `cosign` on `PATH` with
  controllable failures; the examples drive the three modes the way the
  three jobs do (`sbom`, `vex`, `sign`, and the full sequence). Covers: the
  happy path writing all eight report files; each missing or malformed
  document; an OpenVEX that drops a committed statement or changes its
  status; a missing scan record; key generation failure; attestation
  failure; sign failure; verification failure; tampered digest; missing
  digest; missing VEX input; unset registry credentials; the credentials
  reaching the tools only through environment variables (and Cosign's login
  receiving the password on standard input only); the private key never
  appearing in output; the divergence gate (a live HIGH/CRITICAL absent
  from the container scan's report blocks, reported findings pass, aliases
  reconcile, a missing report fails closed) and its D10 refinement — a
  vulnerability whose only HIGH/CRITICAL occurrence sits in
  `ignoredMatches` (VEX-suppressed) and is absent from the container
  scan's report does not block; the attestation contract (cosign 2.6.5
  measured) — each `attest` attaches with no local bundle flag, each
  published bundle is the attached attestation fetched by predicate type
  over the digest-pinned target, and a failed fetch names the document and
  stops before any later attestation; the login contract — the username
  arrives as login's documented flag and the password on standard input
  only. All offline and deterministic.
- `spec/install_tools_spec.sh`: the per-tool installers under a stubbed
  `wget` serving fixture release files — the checksum-verified install
  passes, and the deliberate bad samples fail closed (mismatched checksum,
  missing or malformed version, failed download), never leaving a binary
  behind.
- `spec/check_digests_spec.sh` gains examples for the `ALPINE_IMAGE` pin
  (green, missing, bare tag, malformed).
- `spec/grype_db_spec.sh`: the 18-hour stamp window and fail-closed
  download, under stubbed clock and `grype`.
- The adapter schema check (pre-commit) covers the YAML changes; the Semgrep
  rule `ci/semgrep/pipeline-images.yml` covers the pipeline `image:` lines.
- No Vitest change: nothing under `src/` moves.
- Each new gate is observed both green and failing on a deliberately bad
  sample, as the project's security-gate task rule requires.

## Risks / Trade-offs

- Grype's database is a second download next to Trivy's: -> kept behind its
  own prefetch job and its own cache key (D6), so no gate downloads and a
  failed prefetch stops the supply-chain job instead of producing a stale VEX.
- A Syft version whose CycloneDX output does not inherit the SPDX component
  set: -> measured on Syft 1.57.2 (real alpine and debian catalogues): the
  encoders legitimately differ in representation — CycloneDX purl-shaped
  bom-refs carry a `package-id` qualifier, deb source packages have no SPDX
  purl, SPDX describes the image itself as a `pkg:oci/` package — so the
  step compares the purl *properties*: every CycloneDX component purl must
  exist in SPDX, and every SPDX purl outside that set must be the image's
  own `pkg:oci/` identity; anything else fails closed.
- `--insecure-ignore-tlog` means the signature carries no transparency proof:
  -> the ephemeral-key limitation is documented (D4); the trade-off is the
  accepted cost of avoiding an OIDC/network dependency in this demo.
- Three tool images in one job add pull time: -> pinned digests, pulled once
  per pipeline, and the layer cache is shared with the other tool jobs.
- The new promotion edge delays the first published image until the evidence
  job finishes: -> intended; DAST stays inert so no other pending job blocks
  publication.

## Migration Plan

1. Add the three pins and the guard entries (digest guard green before any job
   runs).
2. Add the script and its ShellSpec, green locally.
3. Wire the job and the promotion `needs:` edge; run the clean pipeline and one
   deliberately bad sample per new gate; publish the evidence artifacts.
4. Rollback: restore `supply-chain` to the deferred declaration and drop the
   promotion edge - no published artifact depends on this change.

## Open Questions

None blocking. The exact job-image composition (single multi-tool image versus
the three pinned images invoked per step, D3) is settled at implementation time
against what the provider can express; it does not change the specs or the task
order.
