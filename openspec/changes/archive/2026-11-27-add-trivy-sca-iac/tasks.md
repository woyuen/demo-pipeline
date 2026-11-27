# Tasks

## 1. Pinned Trivy image and guard

- [x] 1.1 Pin `TRIVY_IMAGE=aquasec/trivy:0.76.2@sha256:6fa071ef8daa2e58b90cbf1710bedca91adbb3bf98693533226f442035b836a6` in `ci/tool-images.env`. Red first: add `TRIVY_IMAGE` to the ShellSpec valid fixture (`spec/check_digests_spec.sh`) and to the guard's required-entry list, run `pnpm test:shell` and observe the failure before the guard change; then verify `pnpm test:shell` and `ci/check-digests.sh` exit 0.
- [x] 1.2 Declare `TRIVY_IMAGE` with the same reference in the `.gitlab-ci.yml` `variables:` block. Verify `mise exec -- check-jsonschema --builtin-schema vendor.gitlab-ci .gitlab-ci.yml` exits 0 and `ci/sast.sh` passes the repository pipeline-images rule on the adapter.

## 2. Shared Trivy helpers and database prefetch

- [x] 2.1 Create `spec/vuln_db_spec.sh` (ShellSpec, stub `trivy` on `PATH`, fake clock via a `DATE`-style override so the 18-hour test is hermetic) covering: no stamp → downloads; stamp younger than 18h → no download; stamp older than 18h → downloads; download failure → exits non-zero. Run `pnpm test:shell` and observe red, then implement `ci/vuln-db.sh` (POSIX shell, `--download-db-only` into `$TRIVY_CACHE_DIR`, `.trivy-db-fetched` stamp) until green.
- [x] 2.2 Add the shared Trivy helpers sourced from `ci/lib.sh`: `TRIVY_BLOCKING_SEVERITY` default `CRITICAL,HIGH`, ignore-file resolution (explicit `--ignorefile`, fail closed when missing, empty file valid), the verdict rule (exit 0 clean, exit 1 blocking finding, any other exit is a scan error that blocks), and the report-exists check. Verify with the specs in groups 3–4; no separate test task, the helpers are exercised through both gates.

## 3. SCA gate script `ci/sca.sh`

- [x] 3.1 Create `spec/sca_spec.sh` (ShellSpec, stub `trivy` emits canned JSON/SARIF and controllable exit codes) covering: clean graph exits 0 and writes `reports/trivy-sca.sarif`; verdict pass exit 1 on HIGH and on CRITICAL makes the gate exit non-zero and names the finding in the report; MEDIUM/LOW only exits 0 with findings kept; verdict pass exit 2 (or any non-0/1) exits non-zero as a scan error; a blocking outcome without a report exits non-zero naming the report; a VEX-suppressed blocking finding exits 0; a configured `VEX_FILE` that does not exist exits non-zero; an ignored finding does not block; a missing `.trivyignore` exits non-zero naming it; a cache directory holding no database exits non-zero; the verdict pass is called with `--severity CRITICAL,HIGH --exit-code 1`, the report passes keep every severity, and both invocations receive `--ignorefile`. Run `pnpm test:shell` and observe red.
- [x] 3.2 Implement `ci/sca.sh` so all specs in 3.1 pass: a verdict pass (`trivy fs --scanners vuln --severity "$TRIVY_BLOCKING_SEVERITY" --exit-code 1 --format json` to a temp file), a full JSON pass into `reports/trivy-sca.json`, and a SARIF pass into `reports/trivy-sca.sarif`, all with `--cache-dir` + `--skip-db-update` from `TRIVY_CACHE_DIR`. Record in the script header whether the pinned image ships `jq`; if it does, collapse the verdict and full JSON passes into one and note it. Verify `pnpm test:shell` is green and `ci/sca.sh` with an empty cache fails closed naming the database.

## 4. IaC gate script `ci/iac.sh`

- [x] 4.1 Create `spec/iac_spec.sh` (ShellSpec, stub `trivy`) covering: clean configuration exits 0 and writes `reports/trivy-iac.sarif`; verdict exit 1 on a HIGH or on a CRITICAL Dockerfile finding exits non-zero and names the file; MEDIUM/LOW only exits 0 with findings kept; verdict exit 2 exits non-zero as a scan error; a missing `.trivyignore` exits non-zero; documentation (`*.md`) is excluded from the scanned path set; the scan uses the configuration mode (`config`), not the image mode. Run `pnpm test:shell` and observe red.
- [x] 4.2 Implement `ci/iac.sh` so all specs in 4.1 pass: `trivy config --scanners misconfig` over the repository (documentation excluded), same verdict/report passes and severity policy, `--format sarif` into `reports/trivy-iac.sarif`, no database requirement. Verify `pnpm test:shell` is green.

  Implementation note: the pinned 0.76.2 binary rejects `--scanners` on the
  `config` subcommand (`FATAL unknown flag: --scanners`), so the gate runs
  plain `trivy config` — the subcommand is already the misconfiguration mode.
  `design.md` D4 was corrected accordingly.

## 5. Committed ignore file, prefetch job and real pipeline jobs

- [x] 5.1 Add the committed `.trivyignore` at the repository root with its header lines and one justified entry per line; verify `ci/sca.sh` and `ci/iac.sh` still pass and that removing the file makes both fail with a message naming it.

  Implementation note: the real scan (pinned image, whole repository) shows
  zero findings on the repository's own configuration and lockfile — all
  noise came from the downloaded `.semgrep-cache/` rule fixtures, which are
  now excluded from the scan scope (`TRIVY_SKIP_DIRS` in `ci/lib.sh`, passed
  as `--skip-dirs` by both gates), not via the ignore file. The file
  therefore ships with its discipline header and no entries; an empty file
  is valid per the design. Verified with the pinned image: both gates exit 0
  and write their SARIF with the file present, and exit 1 naming
  `.trivyignore` when it is removed.
- [x] 5.2 Add the `vuln-db` job in a module under `ci/templates/` (first stage, `image: { name: $TRIVY_IMAGE, entrypoint: [""] }`, `script: ci/vuln-db.sh`, `cache: { key: trivy-db, paths: [.trivycache/], policy: pull-push }`, no artifacts). Verify the adapter passes `mise exec -- check-jsonschema --builtin-schema vendor.gitlab-ci` and that the job body is a single script call with no threshold in YAML.
- [x] 5.3 Promote `sca` from `ci/templates/deferred.yml` to a real job wired to `ci/sca.sh` with `needs: [vuln-db]`, `TRIVY_CACHE_DIR: .trivycache/`, `cache: { key: trivy-db, policy: pull }`, and `artifacts: { when: always, paths: [reports/trivy-sca.sarif] }`, then delete its deferred entry. Verify the schema check passes, `ci/sca.sh` exits non-zero on a deliberately vulnerable fixture lockfile and 0 after removal, and `deferred.yml` no longer declares `sca`.

  Verified with the pinned image against a lodash@4.17.15 lockfile fixture
  (CVE-2020-8203): the gate exits 1 and the SARIF names the CVE; with the
  dependency removed it exits 0 and writes the report.

  Real-pipeline fix (first GitLab run): the pull-only `cache:` entry of the
  `sca` job lacked `paths`, and the runner silently dropped the whole entry —
  the job log shows no "Restoring cache" step at all while `vuln-db` uploaded
  `trivy-db-protected` fine. `paths: [.trivycache/]` is now declared on the
  pull side too, matching the GitLab pull-policy pattern; the gate's
  fail-closed message (`no vulnerability database in '.trivycache/db'`) is
  the spec'd behavior and pointed straight at the missing database.
- [x] 5.4 Promote `iac` from `ci/templates/deferred.yml` to a real job wired to `ci/iac.sh` with `artifacts: { when: always, paths: [reports/trivy-iac.sarif] }`, then delete its deferred entry. Verify the schema check passes and `ci/iac.sh` exits non-zero on a deliberately misconfigured Dockerfile sample and 0 after removal.

  Verified with the pinned image against a root-user Dockerfile sample: the
  gate exits 1 and the SARIF names DS-0002; with the misconfiguration
  removed it exits 0 and writes the report.
- [x] 5.5 Verify the deferred scenario still holds: `deferred.yml` declares only `docker-build`, `container-scan`, `dast`, `supply-chain`, each with `rules: [{ when: never }]` and a future artifact named, and `ci/check-digests.sh` exits 0.

  Note: the pinned `TRIVY_IMAGE` serves the now-real `sca`/`iac` jobs; no
  image was pinned for a deferred job (ZAP, Syft, Cosign and the image build
  remain absent from `ci/tool-images.env`).

## 6. Documentation

- [x] 6.1 Update `README.md`: pipeline table moves `iac` and `sca` to real jobs and lists `vuln-db`; document the CRITICAL/HIGH blocking policy for both gates, the `.trivyignore` scope file, the `reports/trivy-*.sarif` artifacts, and the database prefetch with its 18-hour cache. Verify every command quoted runs as written.
- [x] 6.2 Extend the README "Refreshing a pinned image digest" tool list and procedure to cover Trivy (`aquasec/trivy` in `ci/tool-images.env`, digest re-check) and verify the listed commands match `ci/tool-images.env`.

## 7. Full verification

- [x] 7.1 Run `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:shell`, `ci/check-digests.sh`, and `mise exec -- check-jsonschema --builtin-schema vendor.gitlab-ci .gitlab-ci.yml`; verify all exit 0 and record the real output.

  Real output: `pnpm lint` — "Checked 24 files in 10ms. No fixes applied."
  (after one `pnpm format` fix of the README table); `pnpm typecheck` — exit
  0; `pnpm test` — "Tests 16 passed (16)"; `pnpm build` — exit 0;
  `pnpm test:shell` — "42 examples, 0 failures"; `ci/check-digests.sh` —
  exit 0; `check-jsonschema` — "ok -- validation done".

## Workflow follow-up

- Archive the change once a real GitLab pipeline run has been observed both passing on clean code and failing on a deliberately vulnerable dependency and a deliberately misconfigured Dockerfile, per `openspec/config.yaml` archive guidance.
- Record the Trivy image digest refresh cadence minted at the next pinned-image bump.
