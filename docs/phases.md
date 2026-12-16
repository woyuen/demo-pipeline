# The eight phases: which attack each answers, which file each produces

The first question any reader asks is _why is there so much machinery_. The answer
is that every phase exists because a specific attack against a specific step
of getting software to users is cheap to attempt and expensive to clean up
after. This page names each phase, the attack it answers, and the evidence
file it produces — every file below is published as a pipeline artifact and
linked from the adapters that produce it. The gates explained in plain
words, with a worked attack story each, are in
[why-the-gates.md](why-the-gates.md).

## The flow: stage → scan → promote

```
 docker-build ──► :staging + digest D ──► scan (grype over D) ──► evidence (syft, vex, cbom, cosign)
      │                                                                      │
      │                        any gate fails ⇒ nothing later starts         │
      ▼                                                                      ▼
 source gates (sast, secrets, iac, sca — fail closed)        promotion: audit the evidence set,
                                                             copy D → :<commit SHA>, re-read the
                                                             retained digest, fail closed on mismatch
```

The image is staged under the mutable `staging` tag — the intra-pipeline
handoff only. Every step after the push addresses the image **by digest**,
so a concurrent pipeline overwriting `staging` cannot change what is scanned
or published. The published `<commit SHA>` tag is created only by the
promotion, which runs only after every evidence gate passed, and only when
the digest it holds equals the digest the scan consumed.

The same journey as the adapters schedule it — the `needs:` graph,
simplified to the verdict-critical edges (every job of both clusters feeds
the promotion; the wiring suites enforce the graph entry for entry, and the
collapsed edges are noted where they are):

```mermaid
flowchart TD
    SRC["source gates, diff-aware: sast - secrets - iac"]
    GRYPEDB["grype-db - one database download per 24 h window"]
    DB["docker-build - pushes :staging, records digest D"]
    SCA["sca - grype over the committed dependency graph"]
    SBOM["supply-chain-sbom - syft over D: SPDX + CDX + catalogue"]
    CBOM["cbom-repo / cbom-image over D / cbom-merge"]
    VEXP["supply-chain-vex-prepare - the catalogue must name D"]
    VEX["supply-chain-vex - grype matcher, committed OpenVEX applied"]
    SIGN["supply-chain-sign - cosign: four attestations + digest signature"]
    PROMOTE["docker-promote - audits the evidence set, copies D to the commit-SHA tag, re-reads the retained digest"]

    GRYPEDB --> SCA
    GRYPEDB --> VEXP
    DB --> SBOM
    DB --> CBOM
    DB --> VEXP
    SBOM --> VEXP
    VEXP --> VEX
    VEX --> SIGN
    CBOM --> SIGN
    SIGN --> PROMOTE
    SRC --> PROMOTE
    SCA --> PROMOTE
```

And the digest-equality promise itself, as a sequence:

```mermaid
sequenceDiagram
    autonumber
    participant B as docker-build
    participant R as registry
    participant S as scan and evidence jobs
    participant P as promotion
    B->>R: push the image under :staging
    B-->>S: digest D, as the image.env contract
    S->>R: scan and catalogue by digest sha256:D, never the tag
    S->>S: grype verdict + committed OpenVEX, syft SBOM, CBOM, cosign attestations
    P->>P: audit the evidence set: every report present, D equal to the scanned digest
    P->>R: copy sha256:D to the :commit-SHA tag
    P->>R: re-read the digest the registry retains for the tag
    alt retained digest equals D
        P-->>P: publish (exit 0)
    else any mismatch
        P-->>P: fail closed naming both digests, nothing published
    end
```

## Phase → attack → evidence

| Phase                                      | The attack it answers                                                                                                                                                               | The evidence it produces                                                                                                                                                                                                                                                                                                                             |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **SAST** (Semgrep)                         | A developer's own commit injects an injection, a hardcoded secret consumer, or a bare-tag image reference into the source — the bug ships because nobody reads the diff             | `reports/semgrep.sarif` — diff-aware on merge requests, whole-tree on the default branch; a repository-owned rule also fails the scan on a bare or floating image tag in the pipeline's own `image:` lines                                                                                                                                           |
| **SCA** (Grype over the repository source) | A pinned dependency carries a known CRITICAL/HIGH; the release goes out because the lockfile is never re-checked against a vulnerability database                                   | `reports/grype-sca.json` + `reports/grype-sca.sarif` — catalogues the committed lockfile and manifests, blocks at or above the shared severity threshold unless a committed VEX statement justifies the finding                                                                                                                                      |
| **IaC / configuration** (Trivy)            | The container or deployment configuration ships a real misconfiguration — a root user, a privileged run, a writable root filesystem — that the vulnerability scanners never look at | `reports/trivy-iac.sarif` — scans the Dockerfile, the pipeline definitions and the migration SQL in scope; blocks on CRITICAL/HIGH unless a committed `.trivyignore` entry with its justification covers it                                                                                                                                          |
| **Secrets** (Kingfisher)                   | A credential lands in the commit history and outlives every rotation attempt — the scanner is the last reader before the push makes it permanent                                    | `reports/kingfisher.sarif` — offline (no outbound call), diff-aware via the resolved baseline, scoped by the committed `.kingfisherignore` so the runner's own clone credential never blocks                                                                                                                                                         |
| **SBOM** (Syft)                            | A transitive dependency is later revealed vulnerable and nobody can say whether this image contains it — the remediation starts from an audit instead of an inventory               | `reports/sbom.spdx.json` + `reports/sbom.cdx.json` (both CRA-recognised formats, one catalogue pass so they cannot drift) + `reports/sbom.syft.json` (the native catalogue the matcher consumes), all digest-linked                                                                                                                                  |
| **VEX** (Grype + committed OpenVEX)        | A finding that does not affect this product blocks a release — or worse, one that does is waved through with a hand-written "won't fix" nobody can verify                           | `reports/vex.openvex.json` — the committed statements published byte-for-byte; the matcher's verdict (`reports/grype.json`, `.cdx`, `.sarif`) records each justified finding in `ignoredMatches`; a statement is machine-checked, not prose                                                                                                          |
| **Signing** (Cosign)                       | The artifact published is not the artifact the pipeline scanned — a tag is retargeted, a layer is swapped between scan and release                                                  | `reports/cosign.pub` + `reports/cosign-sbom-spdx.bundle.json`, `reports/cosign-sbom-cdx.bundle.json`, `reports/cosign-vex.bundle.json`, `reports/cosign-cbom.bundle.json` — per-job ephemeral key, four in-toto attestations plus the digest signature, all offline-verifiable; the key itself is pushed to the registry under a digest-naming tag   |
| **Promotion audit** (regctl)               | Everything above passed, but the publish step is where a stale, unscanned, or swapped image sneaks out under the release tag                                                        | `reports/pushed-image-digest.txt` + `reports/pushed-image.env` — the promotion audits the complete evidence set in-job (every report present and non-empty, the recorded digest equal to the scanned one), copies the staged digest to `<commit SHA>`, re-reads the registry's retained digest, and fails closed naming both digests on any mismatch |

## Verifying a release yourself

You were handed an image published under `<commit SHA>` — here is what you
can check without trusting anyone's word:

1. **Resolve the digest, never the tag.** Read the digest the registry
   retains for that tag; that immutable identity is the thing every
   document below is bound to.
2. **Fetch the verification key from the registry itself.** The promotion
   pushed the signing job's public key into the same registry under
   `sha256-<digest>.cosign-pub` — deliberately a durable place, because CI
   artifacts expire and the registry does not. The cross-check is
   built in: a swapped key fails the signature verification against the
   run's published evidence.
3. **Verify the attestations offline.** With that key, the four signed
   in-toto bundles (SBOM SPDX, SBOM CycloneDX, VEX, CBOM) verify against
   the digest — proving the documents you were given are the ones the
   pipeline signed, unmodified.
4. **Read the verdict out of the evidence.** The matcher report
   (`reports/grype.json`) shows every vulnerability finding and, in
   `ignoredMatches`, each one a committed VEX statement justified — the
   "not affected" reasoning is in the artifact, not in a chat message.

The step-by-step commands (registry retrieval of the key, offline
verification) are in
[the verification-key section](github-pipeline.md#the-verification-key-in-the-registry)
of the GitHub adapter page; the same publication lives on both registries
(the wrapper is provider-agnostic).

## Where the evidence lives

Every evidence file above is published as a pipeline artifact — evidence
artifacts keep the platform's default retention, handoff contracts expire —
and each is attached to the scanned digest, never a tag. The producers are
the committed wrappers under `ci/common/wrappers/` (`run-sast.sh`,
`run-sca.sh`, `run-iac.sh`, `run-secrets.sh`, `run-sbom.sh`, `run-vex.sh`,
`run-sign.sh`, `run-cbom-*.sh`, `run-docker-promote.sh`), called byte-for-byte
by [the GitLab adapter](gitlab-pipeline.md) and [the GitHub
adapter](github-pipeline.md); the artifact inventory with formats and
retention classes is in [performance.md](performance.md). What each gate
looks like when it catches its attack is the tour in
[watch-it-fail.md](watch-it-fail.md).
