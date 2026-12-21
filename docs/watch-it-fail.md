# Watch it fail

A gate you have never seen fail is a hope, not a gate. Every gate here was
proven against a deliberate bad sample before it was trusted with a pass.
This page names each gate's bad sample — where the sample is committed or
where a test plants it — and where the failure evidence lives. Every named
test is hermetic, runs offline in seconds, and lives under
[`ci/common/gates/tests/`](../ci/common/gates/tests/) (execute the whole set
with `pnpm test:py`); the gates' reason for being, with a worked attack
story each, is [why-the-gates.md](why-the-gates.md); the
against-a-real-scanner samples are reproducible commands in
[verify-gates.md](verify-gates.md).

## The gates and their bad samples

| Gate                                                  | The bad sample                                                                                                                                                                        | Where it fails                                                                | The failure evidence                                                                                                                                                                                                                                                                                                                                       |
| ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Digest guard** (`check-digests`)                    | A bare `image:tag` or floating `latest` reference in a pinned-image file or the Dockerfile                                                                                            | The pipeline's first check job, before anything runs                          | `test_check_digests.py` — non-`tag@sha256` identities fail naming the entry; a repository-owned Semgrep rule (`ci/common/semgrep/pipeline-images.yml`) fails the SAST scan on the same shape                                                                                                                                                               |
| **SAST** (Semgrep)                                    | A commit whose staged content carries a finding; a rule-set whose pinned revision, tarball digest, or repository URL is malformed or non-HTTPS                                        | Pre-commit hook and the pipeline's `sast` job                                 | `test_sast.py` — the preparation rejects a malformed rules sha, a missing rule file, a non-HTTPS rules repo, a target containing whitespace; `test_local_entry_fails_on_a_finding_sample` plants a finding and the local gate entry fails on it                                                                                                            |
| **Secrets** (Kingfisher)                              | A credential in the scanned content; a finding hidden inside an ignore-file path; a scan that writes no report                                                                        | Pre-commit hook (staged content) and the pipeline's `secrets` job             | `test_secrets.py` — `test_wrapper_still_fails_on_a_finding_outside_the_excluded_paths`, the fail-closed pair for a findings run or a clean run that writes no report, and `test_local_entry_fails_on_a_finding_sample`                                                                                                                                     |
| **IaC / configuration** (Trivy)                       | A deliberately misconfigured Dockerfile (a real misconfiguration the rule set detects) run inside the pinned image                                                                    | The pipeline's `iac` job                                                      | `test_iac.py` — the preparation validates its inputs and the shared blocking severities fail closed; the live misconfigured-Dockerfile run is the refresh procedure's sample in [pins.md](pins.md)                                                                                                                                                         |
| **SCA** (Grype over the source)                       | A `requirements.txt` pinning `pyyaml==5.1`, catalogued and matched offline against the prefetched database                                                                            | The pipeline's `sca` job                                                      | The trial in [verify-gates.md](verify-gates.md): exit non-zero, the finding named in `reports/grype-sca.sarif`, both reports still written; the same sample with a committed `not_affected` OpenVEX statement passes. `test_sca.py` proves the argv, the threshold mapping, and the fail-closed preparation                                                |
| **SBOM** (Syft)                                       | A digest that is not a sha256 identity; a missing digest contract                                                                                                                     | The pipeline's `supply-chain-sbom` job                                        | `test_supply_sbom.py` — `test_wrapper_rejects_a_digest_that_is_not_a_sha256_identity`, `test_wrapper_fails_closed_on_a_missing_input_naming_it`                                                                                                                                                                                                            |
| **VEX matcher** (Grype + committed OpenVEX)           | A catalogue naming a different digest than recorded; a missing or malformed grype-db contract; a blocking run that left no report; a deliberately vulnerable base image (`debian:11`) | The pipeline's `supply-chain-vex` job                                         | `test_supply_vex.py` — the digest mismatch, the missing/malformed contract, `test_wrapper_fails_closed_when_a_blocking_run_left_no_report`, `test_wrapper_fails_closed_when_a_contract_lies_about_the_database`; the vulnerable-base run is the [verify-gates.md](verify-gates.md) trial (exit 2, no promotion job runs)                                   |
| **CBOM chain** (cdxgen, CBOMkit-theia, cyclonedx-cli) | Theia writing nothing or an empty document (it logs failures and exits 0 — the wrapper never trusts the exit code); a digest that is not a sha256 identity; a failed merge tool exit  | The pipeline's `cbom-repo` / `cbom-image` / `cbom-merge` jobs                 | `test_supply_cbom.py` — `test_wrapper_fails_closed_when_no_document_is_written`, `test_wrapper_fails_closed_on_an_empty_document` (both passes), the non-sha256 identity, the propagated tool exit                                                                                                                                                         |
| **Signing** (Cosign)                                  | A tampered document; a foreign CycloneDX component; a statementless VEX; a published VEX differing from the committed one; a tampered digest in offline verification                  | The pipeline's `supply-chain-sign` job                                        | `test_supply_sign.py` — `test_prepare_sign_rejects_a_tampered_document`, `test_prepare_sign_rejects_a_foreign_cdx_component`, `test_prepare_sign_rejects_statementless_vex`, `test_prepare_sign_rejects_a_published_vex_differing_from_the_committed`, `test_driver_fails_on_a_tampered_digest_verification`                                               |
| **Promotion audit** (regctl)                          | Recorded digest ≠ scanned digest; wrong credentials; a copy that fails; a registry retaining no digest for the tag; a pushed verification key differing from the audited one          | The pipeline's `docker-promote` job — the last job, after every evidence gate | `test_docker_promote.py` — `test_wrapper_fails_when_the_recorded_and_scanned_digests_differ`, `test_wrapper_fails_closed_naming_both_digests_on_a_mismatch`, `test_wrapper_fails_closed_naming_the_authentication_failure` (the live wrong-password sample is the [verify-gates.md](verify-gates.md) trial), the key-push and key-mismatch fail-closed set |

## The blocked-run shape

When a gate fails, the shape is always the same, on both providers:

1. **Nothing downstream starts.** Every job declares its `needs:` edge, so a
   failed gate stops its chain — the SBOM never catalogues for a failed
   scan, and the promotion never runs. A failed run publishes no image:
   the `<commit SHA>` tag is never created by anything but a passing
   promotion.
2. **The evidence that exists stays published.** Evidence artifacts upload
   `when: always()` / publish even on failure — a red gate keeps its
   reports, so the failure is auditable, not just visible.
3. **The failure names what is missing.** Preparations fail closed naming
   the absent input (a contract, a digest, a database) — never a bare
   non-zero exit with no diagnosis.
4. **The transients expire, the evidence does not.** A failed run's handoff
   contracts keep the one-day retention floor; the gate reports keep the
   platform default.

As one picture — every path out of a red gate lands on "nothing published":

```mermaid
flowchart TD
    BAD["a deliberate bad sample meets its gate"] --> FAIL["the gate fails, naming what is wrong"]
    FAIL -->|"needs edges"| STOP["nothing downstream starts"]
    FAIL --> KEEP["the evidence written so far stays published, when: always"]
    FAIL --> NAME["the failure names the missing input"]
    STOP --> NOPUB["the promotion never runs - no commit-SHA tag exists"]
```
