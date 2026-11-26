# Tasks

## 0. Image pinning for the adapter

- [x] 0.1 Add `shellspec` `0.28.1` to `mise.toml` with `spec/` + `.shellspec`, and keep `ci/check-digests.sh` to its two sources (pinned image file + Dockerfile FROM/ARG), covered by `pnpm test:shell` (red-green observed).
- [x] 0.2 Add a repository-owned Semgrep rule `ci/semgrep/pipeline-images.yml` (flag any `image:` that is not `tag@sha256`, in inline and `name:` form, accepting `$VAR`), wired as a second `--config` in `ci/sast.sh`; verify the gate fails on a bare-tag sample and passes on the real pipeline.
- [x] 0.3 Retire the bespoke `ci/check-pipeline-refs.sh` (script, spec, lefthook command, CI job); verify `pnpm test:shell`, the schema hook, and `ci/sast.sh` all pass and the bad sample still fails.

## 1. Schema-validate the adapter in the pre-commit hook

- [x] 1.1 Pin `check-jsonschema` `0.39.0` in `mise.toml` (pipx backend) and add the `gitlab-ci-schema` pre-commit command (`glob: "*gitlab-ci*.yml"`, `mise exec -- check-jsonschema --builtin-schema vendor.gitlab-ci {staged_files}`). Verify `mise install check-jsonschema` succeeds and the pinned binary reports version `0.39.0`.
- [x] 1.2 Verify the gate both ways: `mise exec -- check-jsonschema --builtin-schema vendor.gitlab-ci .gitlab-ci.yml` exits 0 on the real adapter, and a scratch file with an unknown top-level key and a malformed `cache` makes it exit non-zero naming the offending keys.

## 2. Implemented wave-1 jobs (lint, secrets) + IaC placeholder

- [x] 2.1 Verify `.gitlab-ci.yml` declares the four ordered stages (`check`, `build`, `package`, `secure`) and the `lint` job runs `pnpm lint` in the `check` stage; the schema hook passes on the file.
- [x] 2.2 Add the `secrets` job: Kingfisher image pinned from `ci/tool-images.env`, `BASELINE_COMMIT="$(ci/baseline-commit.sh)" ci/secrets.sh` (the job image is the scanner), `artifacts` on `reports/kingfisher.sarif` with `when: always`; verify schema pass and that the gate fails closed on a findings exit and downgrades only with `SECRETS_BLOCKING=false`.
- [x] 2.3 Declare the inert `iac` job (Trivy IaC scan) with its future artifact named (Trivy SARIF) and job-level `rules: [{ when: never }]`; verify schema pass and that it is never scheduled.

## 3. Implemented wave-2 jobs (build, test, SAST) + SCA placeholder

- [x] 3.1 Add the `build` job (`pnpm build`) and the `test` job (`pnpm test`) in the `build` stage; verify schema pass and that `pnpm build` and `pnpm test` each exit 0.
- [x] 3.2 Add the `sast` job: Semgrep image pinned from `ci/tool-images.env`, `BASELINE_COMMIT="$(ci/baseline-commit.sh)" ci/sast.sh`, `artifacts` on `reports/semgrep.sarif` with `when: always`; verify schema pass and a deliberate bad sample makes `ci/sast.sh` exit non-zero and write the report.
- [x] 3.3 Declare the inert `sca` job (Trivy dependency scan) with its future artifact named and `rules: [{ when: never }]`; verify schema pass.

## 4. Deferred waves 3–4 placeholders and digest guard

- [x] 4.1 Declare the inert `docker-build` job (`package` stage) and the inert `container-scan`, `dast`, and `supply-chain` jobs (`secure` stage), each naming its future artifact (Trivy SARIF; SPDX and CycloneDX SBOM, OpenVEX and CycloneDX VEX, Cosign attestation and signature) and each `rules: [{ when: never }]`; verify schema pass.
- [x] 4.2 Add a `check-digests` job in the `check` stage running `ci/check-digests.sh`; verify it exits 0 and that a bare-tag fixture makes the guard exit non-zero (covered by `pnpm test:shell`).

## 5. Documentation and full verification

- [x] 5.1 Document the pipeline in `README.md` (stages, real jobs, deferred jobs, baseline handling, report artifacts, the `gitlab-ci-schema` pre-commit hook) and verify every command quoted runs as written.
- [x] 5.2 Confirm the README "Refreshing a pinned image digest" procedure still matches `ci/tool-images.env`; add `check-jsonschema` to the local tool list with its refresh path.
- [x] 5.3 Run `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and `mise exec -- check-jsonschema --builtin-schema vendor.gitlab-ci .gitlab-ci.yml`; verify all exit 0 and report the real output.

## Workflow follow-up

- Archive the change once a real GitLab pipeline run has been observed both passing on clean code and failing on a deliberate sample, per `openspec/config.yaml` archive guidance.
- Confirm no deferred job or tool digest needs a refresh cadence minted at archive time; record it with the future wave's change.
