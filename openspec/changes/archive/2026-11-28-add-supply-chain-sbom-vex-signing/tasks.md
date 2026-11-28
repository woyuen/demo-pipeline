# Tasks

## 1. Pin the supply-chain tools

- [x] 1.1 Add `SYFT_IMAGE`, `GRYPE_IMAGE` and `COSIGN_IMAGE` (`<tag>@sha256:<64 hex>` of the multi-arch index) to `ci/tool-images.env` and declare each once in the root `variables:` block of `.gitlab-ci.yml`; verify `pnpm test:shell` passes `spec/check_digests_spec.sh` with the file listing the three entries.
- [x] 1.2 Add `SYFT_IMAGE`, `GRYPE_IMAGE` and `COSIGN_IMAGE` to the digest guard's required-entry list in `ci/check-digests.sh` and write failing-first ShellSpec examples per entry: removed (guard names it), bare tag (guard names the malformed reference), malformed value; verify `pnpm test:shell` is red before the guard change and green after.
- [x] 1.3 Update the README tool inventory and refresh procedure to name Syft, Grype and Cosign, and document the ephemeral-key limitation and the OpenVEX-only VEX decision; verify the README names the three variables, `ci/tool-images.env`, the published public-key artifact and OpenVEX.

## 2. Grype database prefetch, red first

- [x] 2.1 Write `spec/grype_db_spec.sh` with a fixture root, a stub `date` (prints `FAKE_NOW`) and a stub `grype` logging its arguments, covering: fresh stamp skips the download, a stamp older than 18 hours downloads, no stamp downloads, a failed download writes no stamp and exits non-zero, and the script applies no threshold; verify `pnpm test:shell` fails naming the missing script.
- [x] 2.2 Implement `ci/grype-db.sh` (stamp file, 18-hour window, fail-closed download via `grype db update`) until every example of 2.1 is green; verify no example touches the network.
- [x] 2.3 Add the `grype-db` job body to `ci/templates/check.yml` next to `vuln-db` (`$GRYPE_IMAGE`, `GRYPE_DB_CACHE_DIR=.grypedb`, cache key `grype-db` with `pull-push`, no artifacts) and document the prefetch in the README next to the Trivy one; verify the GitLab CI schema check passes on the staged adapter.

## 3. Supply-chain script, red first

- [x] 3.1 Write `spec/supply_chain_spec.sh` with a throwaway repo root (copy of `ci/`, `vex/`), stub `syft`, `grype` and `cosign` on `PATH` and the happy-path example asserting exit 0 plus `reports/sbom.spdx.json`, `reports/sbom.cdx.json`, `reports/grype.json`, `reports/vex.openvex.json`, `reports/cosign.pub` and three `reports/cosign-*.bundle.json`; verify `pnpm test:shell` fails naming the missing script.
- [x] 3.2 Implement input validation in `ci/supply-chain.sh` (missing `IMAGE_DIGEST`, `CI_REGISTRY_IMAGE`, registry user/password, unreadable `VEX_FILE`, `GRYPE_DB_CACHE_DIR` holding no database, missing `syft`/`grype`/`cosign`) and add one example per missing prerequisite naming it; verify each example passes.
- [x] 3.3 Implement the Syft SBOM passes and add examples for a missing SPDX document, a missing CycloneDX document, an empty document and a component set present in one SBOM but not the other; verify each exits non-zero naming the defect.

  > Amended in flight (pipeline run 2026-11-28): the component-set
  > comparison operates on the purl *properties* — measured on real Syft
  > 1.57.2 catalogues, raw purl extraction fails because the CycloneDX
  > encoder adds purl-shaped bom-refs with a `package-id` qualifier and deb
  > source packages without an SPDX purl, while SPDX describes the image
  > itself as a `pkg:oci/` package. The gate now requires every CycloneDX
  > component purl to exist in SPDX and every SPDX purl outside that set to
  > be the image's own `pkg:oci/` identity.
- [x] 3.4 Implement the Grype VEX pass with the prefetched database and updates disabled, and add examples proving the matcher is invoked with `GRYPE_DB_AUTO_UPDATE=false` and the prefetched cache directory; verify `spec/supply_chain_spec.sh` asserts both on the logged invocation.
- [x] 3.5 Add examples for a missing scan record, a missing OpenVEX, an OpenVEX that drops a committed statement and one that changes its status; verify each fails closed with no VEX artifact claimed.
- [x] 3.6 Add an example proving no CycloneDX VEX is produced and no conversion step runs; verify it asserts the absence of any other VEX artifact in `reports/`.
- [x] 3.7 Implement key generation, three document attestations and digest signing, with examples for key-generation failure, attestation failure and signing failure; verify each exits non-zero naming the step and that the private key value never appears in the log or `reports/`.
- [x] 3.8 Implement offline verification and add examples for a verification failure and a digest that differs from the signed one; verify both exit non-zero and that only a matching signature yields exit 0.
- [x] 3.9 Make `pnpm test:shell` cover the whole group (all examples green) and update the README supply-chain section with the command, the seven artifacts and their linkage to the digest.

## 4. Wire the jobs and the promotion gate

- [x] 4.1 Move the `supply-chain` job body into `ci/templates/secure.yml` with the three pinned tools available (job image composition chosen as design D3 records), `needs: [docker-build, grype-db]`, `dependencies: [docker-build]`, the `grype-db` cache pulled with a pull-only policy, `GRYPE_DB_CACHE_DIR=.grypedb`, `VEX_FILE: vex/openvex.json` and evidence artifacts with `when: always`, and remove it from `ci/templates/deferred.yml`; verify the GitLab CI schema check passes on the staged adapter.

  > Amended in flight (user decisions 2026-11-28): the step is delivered as
  > three sequential jobs (`supply-chain-sbom` → `supply-chain-vex` →
  > `supply-chain-sign`) chained with `needs:`, and the tools are not pinned
  > as images at all — the upstream tool images carry no shell a GitLab job
  > can run (measured), so the three jobs run on the pinned `ALPINE_IMAGE`
  > base and install Syft, Grype and Cosign at job start from
  > checksum-verified releases (`ci/install-*.sh`, versions in
  > `ci/tool-versions.list`).
- [x] 4.2 Add `supply-chain` to the `docker-promote` `needs:` list and update the README pipeline description, job list and stage table (the `grype-db` prefetch in the checks stage); verify the schema check passes and the README describes promotion as gated on the scan plus the supply chain.
- [x] 4.3 Run `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build` and `pnpm test:shell`, and paste their real output when reporting.
- [x] 4.4 Add the divergence gate to the vex mode (user decision 2026-11-28, design D10): fail the job, naming the finding, when Grype reports a HIGH/CRITICAL whose identifiers (primary or related, CVE/GHSA) appear nowhere in the container scan's report; findings the container scan reported are not re-gated; a missing `TRIVY_SARIF` fails closed; wire `container-scan` into the vex job's `needs:`/`dependencies:`; verify hermetically (divergence blocks, reported findings pass, aliases reconcile, missing report fails) and by a deliberately bad sample.
- [x] 4.5 Regression (pipeline run 2026-11-28, design D10 refinement): a HIGH/CRITICAL finding the committed VEX suppresses (`ignoredMatches`, vex-status `not_affected`) that the container scan does not report is not a finding — write the failing ShellSpec fixture first (a grype record carrying the vulnerability only in `ignoredMatches`, absent from the container scan's SARIF; the vex mode must succeed), then cut the walker's input at `"ignoredMatches"` before the split; verify `pnpm test:shell` keeps the existing divergence bad-sample failing and every example green.

## 5. Integration checks

- [x] 5.1 Run a clean pipeline: verify `grype-db` and `supply-chain` succeed, the seven evidence artifacts are downloadable, and `docker-promote` publishes `<commit SHA>`.
- [x] 5.2 Run a deliberately bad sample on the database gate (force the prefetch download to fail): verify `grype-db` fails, `supply-chain` does not run, `docker-promote` does not run and no `<commit SHA>` tag appears.
- [x] 5.3 Run a deliberately bad sample on the evidence gate (a committed OpenVEX statement removed from the stub input): verify `supply-chain` fails, the pipeline fails and nothing is promoted.
- [x] 5.4 Run a deliberately bad sample on verification (tampered digest): verify the job fails naming verification, and record all bad-sample outcomes in the change.

  > Bad-sample outcomes (pipeline runs 2026-11-28): 5.2 — the grype-db
  > download was forced to fail: the `grype-db` job failed, no supply-chain
  > job started and nothing was promoted. 5.3 — a committed OpenVEX
  > statement was removed: `supply-chain-vex` failed, the pipeline failed
  > and nothing was promoted. 5.4 — the verification bad sample:
  > `supply-chain-sign` failed naming the verification and nothing was
  > promoted. Every sample was reverted after its run; every gate is now
  > observed both passing (the clean run 5.1) and failing on a deliberate
  > sample.

## Workflow follow-up

- Archive the change once every gate outcome (passing and failing on a deliberate sample) has been observed.
- Note the Syft, Grype and Cosign digest refresh cadence and the `grype-db` cache window required after archive.
- DAST remains the only deferred job; it is the subject of a separate change.
