# The Cyber Resilience Act evidence map

The pipeline was built to demonstrate a secure supply chain, not to chase a
regulation — and Regulation (EU) 2024/2847 (the Cyber Resilience Act, CRA)
asks, almost clause for clause, for the artifacts this pipeline already
produces. This page maps each obligation to the file the pipeline really
emits. It is an orientation map, not a legal analysis.

## What the CRA is, in three sentences

The Cyber Resilience Act is the European Union's law imposing security
requirements on **products with digital elements** sold in the EU — from
connected devices to standalone software, this repository's kind of product
included. Manufacturers must keep their products secure across the whole
lifecycle: build in the security measures Annex I lists, understand and
manage the vulnerabilities their product carries, report actively exploited
ones (Article 14), and document all of it — then pass a conformity
assessment before affixing the CE marking. The point this page builds on:
most of what the law demands as _documentation_ is exactly what a
disciplined pipeline emits as _evidence_.

## The legal text

The act is **Regulation (EU) 2024/2847 of the European Parliament and of
the Council of 23 October 2024** on horizontal cybersecurity requirements
for products with digital elements, published in the Official Journal on
20 November 2024 (CELEX `32024R2847`). It is one act with one text:
EUR-Lex publishes it in every official language of the Union, and each
language edition is **equally authentic** — the English and French sources
below are the same document, not two texts or a translation pair:

- English edition: <https://eur-lex.europa.eu/legal-content/EN/TXT?uri=CELEX:32024R2847>
- French edition: <https://eur-lex.europa.eu/legal-content/FR/TXT?uri=CELEX:32024R2847>

The dates cited on this page are read from that text (Article 14 for the
reporting obligations, its recitals and Article 113 for the application
calendar).

## The dates (verified 2026-12-16)

- **10 December 2024** — the regulation entered into force.
- **11 September 2026** — the Article 14 reporting obligations apply since
  this date (the ENISA Single Reporting Platform is operational).
- **11 December 2027** — full application, twelve months after this page was
  written. The evidence below is what a product in scope would assemble into
  its technical documentation in that window.

## Obligations to artifacts

| CRA asks for                                                                                                           | This pipeline produces                                                                                                                                                                                                                                                                                                                                                                       | Where                                                                                                                                                                              |
| ---------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Annex I: technical documentation carries a **machine-readable SBOM** in a recognised open format                       | The SBOM job's own comment: _"produces both CRA-recognised formats"_ — Syft catalogues the staged image digest in one pass and emits **SPDX** and **CycloneDX** from the same catalogue, so the two cannot drift; the native catalogue document feeds the vulnerability matcher without a registry contact                                                                                   | `reports/sbom.spdx.json`, `reports/sbom.cdx.json`, `reports/sbom.syft.json` — `ci/common/wrappers/run-sbom.sh`, `.github/workflows/supply-chain.yml` (the SBOM job)                |
| **Vulnerabilities are identified** for the product and its dependencies, with exploitation status driving the response | Grype matches against a prefetched vulnerability database over both the image catalogue and the repository source; a CRITICAL/HIGH finding **blocks** the pipeline, and the full-severity reports are published even when the verdict is red                                                                                                                                                 | `reports/grype.json` (+ `reports/grype.cdx.json`, `reports/grype.sarif`), `reports/grype-sca.json` (+ `.sarif`) — `ci/common/wrappers/run-vex.sh`, `ci/common/wrappers/run-sca.sh` |
| Known limitations are **documented** — the exploited-status reasoning behind each kept risk                            | The committed OpenVEX document is published verbatim as pipeline evidence, and the matcher records every justified finding in `ignoredMatches` beside the statement that justifies it — the reasoning is machine-readable, not a wiki page                                                                                                                                                   | `vex/openvex.json`, published byte-for-byte as `reports/vex.openvex.json` — `ci/common/wrappers/run-vex.sh`                                                                        |
| **Secure development** processes evidence (security testing in CI, controls on the pipeline itself)                    | Every gate is contract-driven and fails closed naming what is missing; the pipeline definition files are owner-governed and allowlisted; the scanners never write into the project                                                                                                                                                                                                           | `reports/semgrep.sarif` (SAST), `reports/kingfisher.sarif` (secrets), `reports/trivy-iac.sarif` (configuration) — `docs/gitlab-pipeline.md`, `docs/github-pipeline.md`             |
| **Update integrity**: updates are delivered in a form whose integrity can be verified                                  | The published `<commit SHA>` tag is created only by the promotion, after the scan and evidence passed, and the promotion re-reads the digest the registry retains and fails closed on mismatch; the SBOM/VEX/CBOM documents ride signed Cosign attestations linked to the image digest, offline-verifiable with the published public key — which the promotion pushes to the registry itself | `reports/cosign-*.bundle.json`, `reports/cosign.pub`, `reports/pushed-image-digest.txt` — `ci/common/wrappers/run-docker-promote.sh`, `docs/phases.md`                             |
| **Crypto agility** — cryptography is inventoried so it can be swapped when it ages                                     | The CBOM inventories the cryptographic assets of both the repository source and the built image (certificates, keys, OpenSSL configuration) in CycloneDX; the application's password hashing itself is configurable at boot (`argon2id` default, `bcrypt` selectable) instead of hardcoded                                                                                                   | `reports/cbom.repo.cdx.json`, `reports/cbom.image.cdx.json`, `reports/cbom.cdx.json` — `ci/common/wrappers/run-cbom-merge.sh`; `docs/notes-api.md` (`HASH_ALGORITHM`)              |

## The honesty rule

This page says _aligned_: the pipeline produces the evidence, and reaching
compliance is work still ahead — the four limits below are exactly that
remaining work, named rather than hidden:

1. **No support period is declared.** Article 14(1) and Annex I ask for the
   support window a product commits to; this demo declares none.
2. **No disclosure policy exists.** The coordinated-vulnerability-disclosure
   channel the regulation expects a product to publish is not defined here.
3. **No Article 14 workflow is wired.** The actively-exploited and severe
   _reporting_ duties (timeline, ENISA platform submission, customer notice)
   need a process this pipeline does not implement — the gates surface
   findings, they do not file reports.
4. **No conformity assessment is performed or claimed.** Nothing here has
   been assessed, notified, or CE-marked, and no page in this repository
   claims otherwise.

The same rule holds repository-wide: a reader who searches these pages for a
compliance claim finds only the evidence files and their limits.
