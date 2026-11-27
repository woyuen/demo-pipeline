# Proposal

## Why

Two of the four declared pipeline stages are still inert: no gate checks what
the application's dependencies pull in (SCA) and none checks the configuration
files shipped with the build (IaC). Both are already declared as jobs in their
final stage with a TODO and their future artifact (a Trivy SARIF), and both
need nothing beyond the repository itself, so they can become real gates now,
before the registry-dependent stages (`docker-build`, `container-scan`, `dast`,
`supply-chain`) make the pipeline depend on external credentials.

## What Changes

- Add Trivy as the SCA scanner: one provider-agnostic gate script under `ci/`
  that scans the committed lockfile and fails the pipeline on CRITICAL/HIGH
  findings that no VEX statement justifies, while MEDIUM/LOW are reported and
  do not block. It produces `reports/trivy-sca.sarif`.
- Add Trivy as the IaC/config scanner: one provider-agnostic gate script under
  `ci/` that scans the build and deployment configuration (Dockerfile,
  pipeline files, migration SQL) with `trivy config`, blocking at CRITICAL and
  HIGH with the same policy, and produces `reports/trivy-iac.sarif`.
- Honour a committed `.trivyignore` for both scans: the exclusion list lives in
  one committed file, is passed explicitly to every scan, and the gates fail
  closed when it is missing, matching the secret scan's ignore discipline.
- Add a vulnerability-database prefetch stage ahead of SCA: a job whose result
  is cached for 18 hours, so the database is downloaded at most once per cache
  window and every SCA run receives it explicitly instead of fetching it. An
  unavailable database leaves SCA without one, and SCA then blocks: a scan that
  could not run never passes as clean.
- Turn the inert `iac` and `sca` jobs into real jobs wired to those scripts, and
  pin the Trivy image (`aquasec/trivy:0.76.2` with its sha256 digest) in the
  single pinned image file.
- Out of scope:
  - The container image scan (`container-scan`), DAST, SBOM/VEX generation,
    image build/push and Cosign signing stay deferred; the container-scan job
    keeps its future artifact (a Trivy image SARIF) and stays inert.
  - Only the lockfile/manifest dependency graph is scanned for SCA; no scan of
    installed or container layers, no licence scanning, no misconfiguration rules
    for files outside the repository.
  - VEX statements are honoured as a justification input for the blocking
    decision (Trivy's `--vex` option) and the signed VEX supply itself remains
    part of the deferred `supply-chain` stage; no VEX file is generated here.
  - Product code and the HTTP API do not change (no route is touched, so nothing
    is BREAKING).
  - Hooks do not run Trivy: SCA and IaC stay CI-only heavy gates.

## Capabilities

### New Capabilities

None. Both gates fit the existing build-toolchain capability, whose ordered
stages, blocked/deferred jobs, pinned tooling and provider adapter boundary it
extends.

### Modified Capabilities

- `build-toolchain`: the SCA and IaC gates become implemented jobs with a
  blocking policy, an 18-hour vulnerability-database prefetch, a committed
  `.trivyignore` scope, published Trivy SARIF reports, and a pinned Trivy
  image; the set of implemented jobs and the set of deferred jobs both change.

## Impact

- `ci/`: two new gate scripts (SCA, IaC) plus a small shared helper for the
  Trivy severity policy, the ignore file and the database hand-off, matching the
  existing `ci/lib.sh` style; ShellSpec specs under `spec/` cover them.
- `.trivyignore`: new committed ignore file at the repository root.
- `ci/tool-images.env`: new `TRIVY_IMAGE` entry
  (`aquasec/trivy:0.76.2@sha256:6fa071…b836a6`); it becomes a required entry
  for the digest guard.
- `.gitlab-ci.yml` and `ci/templates/`: a vulnerability-database job, the
  `iac` and `sca` jobs leave `ci/templates/deferred.yml` and become real jobs in
  the `check` and `build` stages.
- `README.md`: pipeline table, report list, ignore file, and the digest refresh
  procedure.
- No product code, dependency version, API route, or hook changes.
