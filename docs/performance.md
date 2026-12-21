# Measured performance and the artifact inventory

Every number on this page names the run that measured it and the date of
that run — a number without a run does not ship, here or anywhere in the
repository. No figure on this page is estimated.

## The artifact inventory

Each gate's produced files, their formats, and where they attach. Evidence
artifacts keep the platform's default retention; handoff contracts are
transient (the one-hour `expire_in` on GitLab, the one-day retention floor
on GitHub) — the classification lives in
`ci/common/transient-artifacts.list`, enforced entry-for-entry by the wiring
suites (`pnpm test:py`). Every digest-linked document attaches to the
scanned digest, never a tag.

| Producer                                               | Files                                                                                                                                                                     | Format                                                                                            | Attaches as                                                                                     |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| SAST (`sast`)                                          | `reports/semgrep.sarif`                                                                                                                                                   | SARIF                                                                                             | GitLab artifact `reports/semgrep.sarif`; GitHub upload `semgrep-sarif`                          |
| Secrets (`secrets`)                                    | `reports/kingfisher.sarif`                                                                                                                                                | SARIF                                                                                             | GitLab artifact; GitHub upload `kingfisher-sarif`                                               |
| IaC / configuration (`iac`)                            | `reports/trivy-iac.sarif`                                                                                                                                                 | SARIF (its only report file)                                                                      | GitLab artifact; GitHub upload `trivy-iac-sarif`                                                |
| SCA (`sca`)                                            | `reports/grype-sca.json` (full severity) + `reports/grype-sca.sarif`                                                                                                      | JSON + SARIF                                                                                      | GitLab artifacts; GitHub upload `grype-sca` (the pair)                                          |
| Grype database prefetch (`grype-db`)                   | `ci/cache/grypedb/` + `reports/grype-db-ok.env` (`GRYPE_DB_OK=true`)                                                                                                      | database + dotenv contract                                                                        | transient: the one-hour GitLab artifact; GitHub run-scoped uploads `grype-db` and `grype-db-ok` |
| Image build (`docker-build`)                           | `reports/image-digest.txt` + `reports/image.env` (`IMAGE_DIGEST`)                                                                                                         | text + dotenv contract                                                                            | published even on failure; GitHub upload `image-digest`                                         |
| SBOM catalogue (`supply-chain-sbom`)                   | `reports/sbom.spdx.json`, `reports/sbom.cdx.json`, `reports/sbom.syft.json`                                                                                               | SPDX JSON, CycloneDX JSON, native Syft JSON — both CRA-recognised formats from one catalogue pass | GitHub upload `sbom` (the three-document set)                                                   |
| VEX matcher (`supply-chain-vex`)                       | `reports/grype.json`, `reports/grype.cdx.json`, `reports/grype.sarif`, `reports/vex.openvex.json`                                                                         | Grype JSON, CycloneDX, SARIF, OpenVEX (the committed document, byte-for-byte)                     | GitHub upload `matcher` (the four reports)                                                      |
| CBOM chain (`cbom-repo` → `cbom-image` → `cbom-merge`) | `reports/cbom.repo.cdx.json`, `reports/cbom.image.cdx.json`, `reports/cbom.cdx.json` (merged, schema-validated)                                                           | CycloneDX 1.6                                                                                     | GitHub uploads `cbom-repo`, `cbom-image`, `cbom-merged`                                         |
| Signing (`supply-chain-sign`)                          | `reports/cosign.pub` + `reports/cosign-sbom-spdx.bundle.json`, `reports/cosign-sbom-cdx.bundle.json`, `reports/cosign-vex.bundle.json`, `reports/cosign-cbom.bundle.json` | public key + in-toto attestation bundles                                                          | GitHub uploads `cosign-pub`, `cosign-bundles`                                                   |
| Promotion (`docker-promote`)                           | `reports/pushed-image-digest.txt` + `reports/pushed-image.env`; plus the verification key pushed to the registry under `sha256-<digest>.cosign-pub`                       | text + dotenv contract                                                                            | published even on failure, as failure evidence; GitHub upload `pushed-image`                    |

Gate contracts (`secrets-prepare`, `iac-prepare`, `sast-prepare`,
`sca-prepare`, `cbom-merge-prepare`, `supply-chain-vex-prepare`,
`supply-chain-sign-prepare`) are transient handoffs: single-line `KEY=VALUE`
dotenv artifacts, never sourced, never secret.

## The measured durations

The regime measurements are the GitLab runs the
[pipeline-duration-optimization change](../openspec/changes/archive/2026-12-02-pipeline-duration-optimization/)
recorded, plus the later green runs both platforms kept as their record:

| Measurement                                                                                                                             | Value                                         | The run that measured it                                                                                                                                                                                          |
| --------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pre-change pipeline (stage barriers serialized jobs with no data dependency between them)                                               | ~8 minutes end to end                         | GitLab, measured by the single-scanner change (2026-12-02)                                                                                                                                                        |
| First post-change pipeline, green from `check` to `docker-promote`                                                                      | **6 min 05 s**                                | GitLab, the first post-change run (2026-12-02) — the critical path is `max(cheap gates, docker-build) → sbom → vex → sign → promote`                                                                              |
| Cold run (caches empty, cache-fill cost included)                                                                                       | **8 min 53 s**                                | GitLab, the duration-optimization change's first run (2026-12-02)                                                                                                                                                 |
| Warm run, tarball cache declared but not yet named to the helper                                                                        | **4 min 56 s**                                | GitLab run of 2026-12-02 (the `ci/cache/tarball-cache/: no matching files` warning was the symptom)                                                                                                               |
| Warm run, tarball cache active (checksums fetched fresh, tarballs served from cache)                                                    | **5 min 06 s**                                | GitLab run of 2026-12-02 — the tarball saving is within the run-to-run variance of the same pipeline                                                                                                              |
| Green pipeline wall clock (the measurement the one-hour transient window sits ~4x above)                                                | ~10–15 minutes plus queue variance            | GitLab green run of 2026-12-09                                                                                                                                                                                    |
| Evidence size per pipeline                                                                                                              | ~5 MB                                         | GitHub runs of 2026-12-10                                                                                                                                                                                         |
| The image build alone                                                                                                                   | 75 s locally, ~2–3 minutes in CI              | measured under the build-storage decision (under the 3-minute line the build-cache decision table draws), recorded with the duration-optimization change (2026-12-02)                                             |
| First post-showcase pipeline, green end to end                                                                                          | **6 min 07 s**                                | GitLab merge-request run of 2026-12-16 — the standing measured-facts run after the curate-the-showcase change: comments and docs cost nothing functional                                                          |
| First post-showcase pipeline, green end to end                                                                                          | **6 min 42 s**                                | GitHub pull_request run of 2026-12-16 — the same confirmation on the second adapter                                                                                                                               |
| The fork-guard change's pull-request run, green end to end                                                                              | **6 min 06 s**                                | GitHub pull_request run of the restrict-fork-mr-pipelines branch (2026-12-21, run on commit `ab5ad11b`)                                                                                                           |
| The fork-guard change's GitLab merge-request pipeline — **the guarded recipe's positive case**: a same-project merge request still runs | **4 min 21 s** (reported possibly cache-warm) | GitLab merge-request pipeline `3228292983` of 2026-12-21, `merge_request_event` on commit `ab5ad11b` — the first live run under the guarded rules, and it started exactly as a same-project change request should |
| The fork-guard merge's trunk run, green end to end                                                                                      | **5 min 04 s**                                | GitLab trunk pipeline `3228388205` of 2026-12-21 on commit `bdeb9d4` (created 13:11:42, finished 13:16:54) — the first trunk run under the guarded recipe                                                         |
| The fork-guard merge's trunk run, green end to end                                                                                      | **6 min 56 s**                                | GitHub push run `50808089746` of 2026-12-21 on the same commit — both trunks verified the guarded recipe on the same history                                                                                      |

Two facts ride alongside the numbers, each with its own measurement:

- **The promotion is a copy, not a transfer.** One registry-to-registry
  `regctl image copy` from the staged digest (measured: the copy preserved
  the staged digest exactly — the trial run of 2026-12-09, regctl 0.12.0,
  recorded in [verify-gates.md](verify-gates.md)).
- **The build is cold and ephemeral by measurement.** The persisted buildah
  storage cost more to fill, restore and save than the warm run saved, so
  no project cache is declared on the build job (the build-storage
  decision, measured 2026-12-02; the reverted experiment's facts stay
  recorded in the `ci/common/wrappers/run-docker-build.sh` header).

## The currency of these numbers

The most recent measured pipeline runs are the six runs of 2026-12-16 and
2026-12-21 recorded in the table, closing on the fork-guard merge's trunk
runs (GitLab 5 min 04 s, GitHub 6 min 56 s — both green on the same
commit `bdeb9d4`, the first trunk runs under the guarded recipe). The
2026-12-02 regime measurements and the earlier green runs remain the
record below. The pattern stays: the first real pipeline run after any
change re-confirms that nothing functional moved, and its numbers are
recorded against that run's date when they arrive.
