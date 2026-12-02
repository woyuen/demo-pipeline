# Tasks

## 1. SCA gate re-tooled to Grype (design D1, D2)

- [x] 1.1 Measure the pinned Grype 0.122.1 behaviors the new gate depends on,
  using a local prefetched database (`ci/grype-db.sh`) and a throwaway scan
  target: (a) `grype dir:<path> --fail-on high -o json -o sarif` writes both
  outputs before exiting 1 on a blocking finding; (b) a finding suppressed by a
  committed `not_affected` statement stays outside the blocking set; (c) the
  source scan catalogues `pnpm-lock.yaml`, `package.json`, and
  `requirements.txt` in a clean checkout. Record the measured facts in the
  `ci/run-sca.sh` header comment. If (a) fails, adopt the two-pass split
  (verdict pass + evidence pass) per design D2 and record that instead.
  Verify: the wrapper header documents each measured fact and which fallback,
  if any, was taken.
- [x] 1.2 Rewrite `test/gates/test_sca.py` first (red): the preparation fails
  closed naming what is missing on an absent/unreadable `VEX_FILE`, a missing
  grype-db cache, and a malformed `SCAN_BLOCKING_SEVERITY`; the contract
  carries the complete argv (scan target, `--fail-on` from the shared
  threshold, `--vex`, both output paths, `--skip-dirs`); no `.trivyignore` is
  read anywhere. Then rewrite `ci/gates/sca.py` to pass it (drop the
  trivy-db/trivyignore logic, validate the grype-db cache like the matcher
  preparation does). Verify: `pnpm test:py` green and the new fail-closed
  cases visibly exercise the missing-input paths.
- [x] 1.3 Rewrite `ci/run-sca.sh` as the grype wrapper: the 0/1/other
  exit-code split (1 = blocking finding, anything else = scan error that
  blocks in every mode, both naming `reports/grype-sca.sarif`), the
  report-presence check, credentials-free (the pass scans the checkout, never
  the registry). Extend the hermetic wrapper tests with a stubbed `grype` on
  `PATH` (exit 0 clean, exit 1 blocking, exit 2 error). Verify: `pnpm test:py`
  covers all three verdict paths and a blocking run without its report fails
  closed.
- [x] 1.4 Deliberate bad samples and trial commands: a stubbed HIGH match
  blocks the gate; the same HIGH suppressed by a VEX statement passes with the
  finding recorded as non-blocking; both reports are published on the failing
  run. Document the local trial command against the real pinned Grype in the
  README trial section. Verify: the bad-sample cases pass in `pnpm test:py`,
  and the documented trial command runs as written.

## 2. The IaC gate stays on Trivy (user decision 2026-12-02, after the checkov measurement)

- [x] 2.1 Rewrite `test/gates/test_iac.py` first (red): the preparation
  validates the renamed `SCAN_BLOCKING_SEVERITY` and the committed
  `.trivyignore`, and carries no VEX input (a configuration scan adjudicates
  no vulnerabilities, so `--vex` is dead weight there; VEX stays with the
  grype gates); the contract keeps the three-pass argv over the unchanged
  scan scope (container build definition, pipeline definitions, SQL
  migrations). Then update `ci/gates/iac.py` to pass it. Verify: `pnpm
  test:py` green with every fail-closed case named (missing ignore file,
  malformed severity), and no `--vex` in any computed argv.

## 3. The image verdict moves into the matcher pass (design D3, D5)

- [x] 3.1 Rewrite the matcher preparation tests first (red, in
  `test/gates/test_supply_vex.py` and `test_supply_sign.py`): the vex
  preparation validates `SCAN_BLOCKING_SEVERITY` and the grype-db cache, and
  its contract carries `--fail-on` plus the existing outputs; the sign
  preparation no longer requires `TRIVY_SARIF` and no divergence cross-check
  exists (a missing container-scan report is no longer an input at all). Then
  implement both changes in `ci/gates/supply_chain.py`. Verify: `pnpm test:py`
  green; every removed assertion is visibly gone from the suite.
- [x] 3.2 Rewrite `ci/run-vex.sh`: the 0/1/other exit-code split (1 = a
  blocking image finding, naming `reports/grype.sarif`; anything else = scan
  error that blocks in every mode), keeping the single-pass evidence outputs
  and the verbatim OpenVEX publication. Hermetic tests drive a stubbed grype
  through all three paths. Verify: `pnpm test:py` covers clean, blocking, and
  error; the bad sample (a stubbed HIGH image finding no VEX statement
  justifies) blocks.
- [x] 3.3 Delete the container-scan gate and the trivy-db prefetch (test
  first): rewrite `test/gates/test_docker_promote.py` (red) so the promotion
  audit expects `reports/grype-sca.sarif` and `reports/checkov-iac.sarif`
  instead of `reports/trivy-image.sarif`; drop the vuln-db cases from
  `test/gates/test_residual_shell.py` (the grype-db cases stay); then remove
  `ci/gates/container_scan.py`, `test/gates/test_container_scan.py`,
  `ci/run-container-scan.sh`, `ci/vuln-db.sh`, and update
  `ci/gates/docker_promote.py` to pass. Verify: `pnpm test:py` green and no
  `container_scan`/`vuln-db` reference remains under `ci/` or `test/gates/`.
- [x] 3.4 VEX continuity check: run the matcher (live trial per the README
  commands) against the staged-digest catalogue and confirm the two committed
  statements (`CVE-2026-107494`, `CVE-2026-124709`) still suppress their
  findings — the same file now adjudicates both the SCA gate and the image
  verdict. Verify: the trial records both findings as suppressed and the pass
  exits clean; no statement is re-authored.

## 4. Provider adapter rewiring (design D6, D10)

- [x] 4.1 Rewire `.gitlab-ci.yml` and `ci/templates/`: delete
  `ci/templates/vuln-db.yml` and the container-scan job pair; the sca chain
  moves to the alpine base with `ci/install-grype.sh` and a pull-only
  `grype-db` cache; the iac job keeps `$TRIVY_IMAGE` (no new image variable)
  and drops its trivy-db cache declarations; `docker-build-prepare` gets
  `needs: []` so the image chain starts at pipeline start; every job declares
  explicit `needs:` (the promotion preparation needs the full evidence set
  minus container-scan); no threshold, flag, or exit-code mapping appears
  inline. Verify: the pre-commit adapter schema check and the Semgrep image
  rule pass on the staged files, and `PYTHONPATH=ci python3 -m
  gates.check_digests` accepts the unchanged image file.
- [x] 4.2 Record the measured wall-clock: run the pipeline on GitLab, capture
  the duration before this change (from the last pre-change pipeline) and
  after, and write both numbers plus the new pipeline diagram into the README.
  Verify: the README states both durations and the diagram matches the
  rewired graph.

## 5. Cleanup and cross-cutting documentation

- [x] 5.1 Remove the stale Trivy surface left by the removed
  vulnerability-scanning roles: the trivy-db mentions in `ci/templates/`'s
  sca/iac jobs (the `TRIVY_CACHE_DIR` variables and pull-only caches left
  behind by the deleted `vuln-db` job) and any Trivy mention that still
  describes the SCA or container-scan roles (e.g. `requirements.txt`'s header
  comment). The live IaC surface stays: `.trivyignore`, the `TRIVY_IMAGE`
  entry in `ci/tool-images.env` and the root `variables:` block, the
  `shell:trivy` permission line in `opencode.jsonc`, and the IaC gate
  itself. Verify: `grep -ri trivy` over the tracked tree returns matches only
  where Trivy is still the live tool (the IaC gate, its ignore file, its
  image pin, the adapter's iac jobs), in `openspec/` (history and this
  change's delta files), and in this change's measurement records;
  `pnpm lint`, `pnpm lint:py`, and `pnpm test:py` stay green.
- [x] 5.2 Update the standing instructions that still name the removed
  scanner roles: the AGENTS.md heavy-gate list (now Grype, Trivy, Syft, Cosign
  in CI only — Grype for vulnerability scanning, Trivy for IaC) and the
  `openspec/config.yaml` context block (the stages sentence names Grype for
  SCA and Trivy for the configuration scan with the single prefetched Grype
  database; the gate-blocking-policy sentence names Grype/Trivy and keeps the
  VEX justification policy). Verify: both files name the current tool set with
  no Trivy mention outside the IaC role and no behavior change is implied
  beyond what the specs deltas state.
- [x] 5.3 Rewrite the README pipeline sections: the stage diagram
  (dependency-driven scheduling), the per-gate descriptions (SCA via grype,
  IaC unchanged on trivy, the matcher pass as the image verdict), the evidence
  artifact list, the local trial commands, and the refresh procedure (a Grype
  bump now re-runs both vulnerability gates; a `TRIVY_IMAGE` digest bump
  re-runs the IaC gate). Verify: every documented trial command runs as
  written where it is offline-runnable, and the artifact list matches the
  rewired pipeline.

## 6. Integration verification

- [x] 6.1 Full local suite on the finished change: `pnpm lint`,
  `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm lint:py`, `pnpm test:py`
  all green, reporting the actual output of each. Verify: every command exits
  0 with the real output reported.
- [x] 6.2 Bad-sample sweep across the re-tooled gates in one run: the SCA
  gate and the matcher pass each fail on their deliberate bad sample and pass
  clean; every fail-closed input (missing VEX file, missing database cache,
  missing ignore file, malformed severity variable) is exercised by a visible
  test. Verify: `pnpm test:py` shows each bad-sample case by name.
- [x] 6.3 One end-to-end GitLab pipeline: green from check to
  `docker-promote`, the promotion publishing `<commit SHA>` with the digest
  equality verified, the evidence set complete (SBOM pair, grype reports,
  OpenVEX, cosign bundles, digests), and the duration recorded against the
  baseline. Verify: the pipeline run publishes the tag and the README records
  the run with its wall-clock.

## Workflow follow-up

- Archive the change only after task 6.3: every gate has then been observed
  passing and failing on its deliberate sample, per the archive guidance.
- After archive, the pinned-digest refresh cadence widens: a Grype version
  bump re-runs both vulnerability gates (SCA and matcher), a `TRIVY_IMAGE`
  digest bump re-runs the IaC gate — the README refresh procedure is the
  reference.
