# Proposal

## Why

The pipeline scans substantially the same content three times with two scanners
and two prefetched databases — Trivy over the lockfile (SCA), Trivy over the
staged image (container scan), Grype over the Syft catalogue of the same
image — and its stage barriers serialize jobs with no data dependency between
them (the image build waits for every build-stage gate, ~8 minutes end to end).
The user decided on 2026-12-02 to consolidate on a single vulnerability
scanner, to use a dedicated IaC scanner, and to make the wall-clock follow the
dependency graph, deliberately trading away the two-scanner divergence design
(D10 of the 2026-11-28 supply-chain change).

## What Changes

- **Grype becomes the only vulnerability scanner.**
  - The SCA gate is re-tooled from a Trivy filesystem scan to a Grype scan of
    the repository source — the same committed dependency graph
    (`pnpm-lock.yaml`, `package.json`, `requirements.txt`) — with the unchanged
    policy: CRITICAL/HIGH findings that no VEX statement justifies block;
    MEDIUM/LOW report without blocking. Artifacts: `reports/grype-sca.json`,
    `reports/grype-sca.sarif`.
  - The supply-chain matcher pass (Grype over the Syft catalogue of the staged
    digest) is promoted from evidence to **the image blocking verdict**: the
    same CRITICAL/HIGH blocking policy, the same committed `vex/openvex.json`
    input. Artifacts unchanged: `reports/grype.json`, `reports/grype.cdx.json`,
    `reports/grype.sarif`, `reports/vex.openvex.json`.
  - Trivy exits as a vulnerability scanner: the `container-scan` job pair, the
    D10 divergence cross-check, and the `vuln-db` (trivy-db) prefetch job are
    removed. The one prefetched database (`grype-db`) now serves both Grype
    gates.
- **The IaC gate stays on Trivy, unchanged** (decided 2026-12-02, after the
  checkov evaluation was measured and rejected): same scan scope (the container
  build definition, the pipeline definitions, the SQL migrations), same
  CRITICAL/HIGH severity policy, same committed `.trivyignore`, same
  `reports/trivy-iac.json` / `reports/trivy-iac.sarif`. The measured reason:
  OSS Checkov (bridgecrew/checkov 3.4.14, dockerfile framework) carries no
  severity metadata on any check — every finding reports `severity: null`, so
  `--hard-fail-on HIGH,CRITICAL` never fires and the specified blocking policy
  is unimplementable; blocking on every finding instead would be a different,
  stricter policy than the spec. Keeping Trivy needs no gate rewrite; its
  preparation only drops the dead VEX input (a configuration scan adjudicates
  no vulnerabilities) and adopts the renamed shared threshold variable.
  `TRIVY_IMAGE` stays pinned; no `CHECKOV_IMAGE` is added.
- **Dependency-driven, fail-fast scheduling.** Every job declares explicit
  `needs:`; stages become grouping only; the image build chain starts at
  pipeline start and overlaps every analysis gate instead of waiting for the
  whole build stage. The cheap gates (lint, check-digests, secrets,
  gate-logic) still start first and report first. Two jobs disappear
  (`vuln-db`, `container-scan` pair). Target: roughly halve the current ~8
  minutes, measured on GitLab as part of the change.
- **Promotion evidence set.** The promotion audit drops
  `reports/trivy-image.sarif` and swaps `reports/trivy-sca.sarif` for
  `reports/grype-sca.sarif`; the IaC report it already audits
  (`reports/trivy-iac.sarif`) is unchanged. The published tag still appears
  only after every gate passed, verified against the same digest.

Deliberate trade, stated plainly: removing the container scan removes the
second independent catalogue of the image and the divergence gate that
compared the two scanners. One scanner, one database, one VEX adjudication
record is the accepted design; a future change would have to re-introduce a
second scanner to restore defense in depth.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: the SCA gate requirement moves from Trivy to Grype (new
  report names, prefetched grype-db instead of trivy-db); the IaC gate
  requirement stays on Trivy unchanged; the ignore-file requirement is
  modified (only the configuration scan consumes the committed ignore file —
  the dependency scan's exclusions are the committed VEX statements); the
  trivy-db prefetch requirement becomes the grype-db prefetch serving both
  Grype gates; the container-scan gate requirement and its registry-image
  requirement are removed; the stage-order requirement becomes
  dependency-driven scheduling; the promotion-workflow requirement names the
  matcher pass as the image verdict; the image-variable requirement is
  untouched (`TRIVY_IMAGE` stays pinned, no `CHECKOV_IMAGE`; the
  registry-credentials requirement is untouched: the catalogue tool keeps
  authenticating through its documented environment variables).
- `supply-chain-provenance`: the matcher pass gains the image blocking
  verdict; the divergence requirement is removed; the supply-chain blocking
  requirement carries the severity verdict it previously disclaimed; the
  promotion gating references the matcher verdict instead of the container
  scan.

## Impact

- Gate logic (`ci/gates/`): `sca.py` rewritten; `container_scan.py` removed;
  `iac.py` modified (the shared threshold variable name, no VEX input);
  `supply_chain.py` (vex and sign modes) and `docker_promote.py` (evidence
  set) modified.
- Wrappers (`ci/`): `run-sca.sh` and `run-vex.sh` rewritten; `run-iac.sh`
  unchanged; `run-container-scan.sh` and `vuln-db.sh` removed.
- Provider adapter: `ci/templates/{check,build,package,secure}.yml` rewired,
  `ci/templates/vuln-db.yml` removed; the root `variables:` block keeps
  `TRIVY_IMAGE` and adds nothing.
- Pinning: `ci/tool-images.env` is unchanged (`TRIVY_IMAGE` stays);
  `ci/tool-versions.list` is unchanged (Grype was already pinned there).
- Committed inputs: `.trivyignore` stays (the IaC gate still reads it);
  `vex/openvex.json` unchanged (its two statements must be re-verified
  against the new gate, not re-authored).
- Gate tests: `test/gates/test_sca.py` and `test_docker_promote.py`
  rewritten; `test_iac.py`, `test_supply_vex.py`, `test_supply_sign.py`
  modified; `test_container_scan.py` removed; `test_residual_shell.py` drops
  its vuln-db cases.
- Documentation: README pipeline sections and trial commands, `AGENTS.md`
  heavy-gate list, and the `openspec/config.yaml` context block (it still
  names Trivy as the SCA/image scanner; IaC stays Trivy).
- Not affected: the product API and its specs (`service-health`,
  `supply-chain-database`), the local hooks (lint, typecheck, test, Kingfisher,
  Semgrep through `ci/gates/local.py`), and the Syft/Cosign evidence chain.

## Out of Scope

- No second vulnerability scanner and no replacement for the divergence gate:
  defense-in-depth through scanner disagreement is dropped, not relocated.
- No change to the product API, its routes, or its security behaviors.
- No local (pre-commit/pre-push) execution of Grype, Checkov, Syft, or Cosign:
  heavy gates stay CI-only; the hooks keep their current surface.
- No merging of the supply-chain jobs (sbom/vex/sign stay three pairs), no
  second provider adapter, no `pnpm typecheck` CI job, no CycloneDX VEX
  document (stays rejected), no keyless signing, no change to the
  stage-scan-promote registry flow (staging tag, digest handoff, promotion
  verification all unchanged).
