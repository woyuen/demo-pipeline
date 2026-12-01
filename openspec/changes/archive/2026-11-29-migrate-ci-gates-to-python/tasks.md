# Tasks

## 1. Remove DAST

- [x] 1.1 Delete `ci/templates/deferred.yml` and its `include:` entry from `.gitlab-ci.yml`; verify by staging the adapter change that the pre-commit schema check passes and `pnpm lint` exits 0
- [x] 1.2 Remove the DAST/ZAP mentions from `openspec/config.yaml` (project context), the README, and the `service-health` Purpose (`openspec/specs/service-health/spec.md`, edited directly per the OpenSpec tooling); verify a repository-wide search for DAST/ZAP returns only this change's artifacts and `openspec validate "migrate-ci-gates-to-python"` passes

## 2. Python bootstrap

- [x] 2.1 Resolve the current `python:3.13-slim` tag and digest and add `PYTHON_IMAGE` to `ci/tool-images.env`, the root `variables:` block, and the digest guard's expected entries; verify `ci/check-digests.sh` exits 0 and that it fails on a temporary bare-tag entry before restoring the pin
- [x] 2.2 Pin local Python through mise (`mise.toml`, 3.13 minor) and add the gitignored `.venv` plus `requirements.txt` (pytest, ruff, exact pins), documenting the bootstrap in the README; verify `mise exec -- python --version` prints the pinned minor and the documented venv setup runs as written
- [x] 2.3 Add `pnpm test:py` (pytest on `test/gates/`) and `pnpm lint:py` (ruff over `ci/gates` and `test/gates`), chaining ruff into the lefthook hooks alongside `pnpm lint` (the CI lint job keeps `pnpm lint` on the Node image, so the ruff chain attaches as its own script — no pinned image carries both pnpm and Python); verify with a first hermetic test written red-then-green that `pnpm test:py` exits 0, and that a deliberately introduced ruff violation makes `pnpm lint:py` fail (then removed)
- [x] 2.4 Wire the gate-logic test job (`PYTHON_IMAGE`, runs the shared `ci/` wrappers that `pnpm lint:py` and `pnpm test:py` call) into the build stage; verify the adapter passes the pre-commit schema check and the job body calls only the shared ci/ wrappers

## 3. Contract library

- [x] 3.1 Write the failing unit tests for the dotenv writer (single-line `KEY=VALUE`; a value containing a line break is rejected, naming the offending key), then implement it in the contracts module; verify `pnpm test:py` is green and the line-break sample still fails
- [x] 3.2 Write the failing unit tests for image reference validation (tag plus sha256 required; bare tag, floating tag, and unresolved `${...}` rejected, naming the reference), then implement; verify `pnpm test:py` is green with the bad samples asserting rejection

## 4. First gates: digest guard, SAST, secrets

- [x] 4.1 Port the digest guard's ShellSpec tests to pytest (red), implement the guard as a Python preparation running on `PYTHON_IMAGE`, and rewire its job; verify `pnpm test:py` is green and the bad sample (a pinned-file fixture with a bare tag) fails the guard under test
- [x] 4.2 Port the SAST ShellSpec tests to pytest (red), then implement `prepare_sast`, the `ci/run-sast.sh` wrapper, and the local entry (`ci/gates/local.py sast`) chaining preparation, tool, and verdict; rewire the CI job and the lefthook hooks to the local entry; verify `pnpm test:py` is green, a finding fixture fails the local gate (bad sample), and the clean tree passes with no tracked file modified
- [x] 4.3 Port the secrets ShellSpec tests to pytest (red), then implement `prepare_secrets`, the `ci/run-secrets.sh` wrapper, and the local entry for the gate; rewire the CI job and the hooks; verify `pnpm test:py` is green and the bad sample (a fixture fake secret) fails the gate naming the file and rule

## 5. Trivy gates: SCA, IaC, container scan

- [x] 5.1 Port the SCA ShellSpec tests to pytest (red: verdict classification, ignore file, VEX arguments, prefetched database, report requirement), then implement the preparation, `ci/run-sca.sh`, and the chained evidence validation; rewire the job; verify `pnpm test:py` is green and the bad samples fail: a blocking HIGH fixture fails the gate while MEDIUM/LOW only report, and a missing report after a blocking run fails closed
- [x] 5.2 Port the IaC ShellSpec tests to pytest (red), then implement the preparation, `ci/run-iac.sh`, and the chained validation; rewire the job; verify `pnpm test:py` is green and the bad samples fail (HIGH configuration finding blocks; missing ignore file fails closed)
- [x] 5.3 Port the container-scan ShellSpec tests to pytest (red: digest target from the build contract, prefetched database, no re-download), then implement the preparation and `ci/run-container-scan.sh`; rewire the job; verify `pnpm test:py` is green and the bad samples fail (a tag instead of a digest is rejected at preparation; a missing database fails closed)

## 6. Build and promotion

- [x] 6.1 Port the docker-build ShellSpec tests to pytest (red), then implement the preparation (registry and environment validation, contract), `ci/run-docker-build.sh` (buildah build, staging push, push output recorded), and the record-digest post step validating the push result into `reports/image.env` and `reports/image-digest.txt` dotenv artifacts; rewire the job; verify `pnpm test:py` is green and the bad samples fail (a push result without a sha256 digest fails the record step closed; a missing registry variable fails before any build)
- [x] 6.2 Port the docker-promote ShellSpec tests to pytest (red), then implement `prepare_promote` — auditing the complete evidence set (every expected report exists and is non-empty) and the digest equality — plus `ci/run-docker-promote.sh`; rewire the job; verify `pnpm test:py` is green and the bad samples fail (a missing or empty report fails the audit naming it; a promoted digest differing from the scanned digest fails closed naming both)

## 7. Supply chain

- [x] 7.1 Port the sbom-mode ShellSpec tests to pytest (red), then implement `prepare_sbom` (validates the digest contract and every input) and `ci/run-sbom.sh` (pinned alpine, checksum-verified Syft install, catalogue by digest); rewire the job; verify `pnpm test:py` is green and the bad samples fail (a bare-tag target fails the preparation; a missing or empty SBOM document is caught by the consuming validation in 7.2)
- [x] 7.2 Port the vex-mode ShellSpec tests to pytest (red), then implement `prepare_vex` — validating that the SBOM documents name the recorded digest, the committed VEX input, the prefetched database, and the container-scan report — and `ci/run-vex.sh` (pinned alpine, checksum-verified Grype install, matcher with the committed VEX, OpenVEX published and verified identical to the committed input); rewire the job; verify `pnpm test:py` is green and the bad samples fail (a missing container-scan report fails closed; an SBOM naming a different digest is rejected)
- [x] 7.3 Port the sign-mode ShellSpec tests to pytest (red), then implement `prepare_sign` — validating every document, running the divergence cross-check against the container-scan report, and computing every signing argument — and the slim single-job shell driver (key generation, three attestations, signature, offline verification, key hygiene); rewire the job; verify `pnpm test:py` is green and the bad samples fail (a tampered digest fails the offline verification; a HIGH/CRITICAL finding absent from the container scan fails `prepare_sign` naming it; the generated private key appears in no artifact or log)
- [x] 7.4 Rewire the supply-chain job chain (preparation → execution with `needs:`, dotenv and report artifacts, evidence published `when: always`); verify the adapter passes the pre-commit schema check and the chain order matches the design (sbom → vex → sign → promote)

## 8. Retire ShellSpec

- [x] 8.1 Delete `spec/`, remove `pnpm test:shell` and the mise shellspec pin; verify `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and `pnpm test:py` all exit 0 and a repository-wide search finds no shellspec reference

## 9. Rules and documentation

- [x] 9.1 Rewrite the working rules in AGENTS.md and `openspec/config.yaml` (project context and apply guidance) from POSIX-shell gates to Python gate logic with shared wrappers and dotenv contracts; verify each documented command runs as written
- [x] 9.2 Update the README (prepare/execute/audit architecture, contract rules, local development setup, `PYTHON_IMAGE` refresh procedure); verify the documented commands run as written

## 10. Integration verification

- [x] 10.1 Run the full local surface (`pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py`, `ci/check-digests.sh` or its Python successor) on the clean tree and confirm every command exits 0
- [x] 10.2 Exercise the local gate entry end to end (clean tree passes; each gate's deliberately bad sample fails it with a message naming the missing artifact) and confirm no gate run modifies tracked files (`git status --short` clean)

## Workflow follow-up

- Archive the change only after every migrated gate has been observed both passing and failing on its deliberate sample (project archive guidance).
- After archive, `PYTHON_IMAGE` (`ci/tool-images.env`) and the pytest/ruff pins (`requirements.txt`) join the pinned versions that need an occasional explicit, reviewable refresh.
- Deferred to its own follow-up change (operator decision 2026-11-29): regroup the gate scripts into per-gate folders — `ci/scripts/<gate>/` holding that gate's `prepare.sh`, `run.sh`, and supporting files. The folder carries the gate name, so the files drop the redundant `-<gate>` suffix (e.g. `ci/scripts/sca/prepare.sh`, not `prepare-sca.sh`). Touches the spec deltas that name paths (`ci/baseline-commit.sh`), design.md, the README, and the provider templates, so it starts from a fully green migration.
