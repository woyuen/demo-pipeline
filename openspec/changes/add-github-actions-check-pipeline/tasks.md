# Tasks

Every task is a red-green-refactor increment: the failing test is written and
run first (`pnpm test:py`), then the minimal implementation, then refactor
with the suite green. `pnpm lint:py` rides along with every gate-logic
change, `pnpm lint` with every other file. No task bypasses hooks or weakens
a check; the GitLab adapter and every `ci/` gate file stay byte-identical
throughout.

## 1. Contract loader (provider plumbing, no gate policy)

- [x] 1.1 Loader `ci/load-contract.sh`: red — new `test/gates/test_load_contract.py` cases with `$GITHUB_ENV` pointed at a temp file: a valid contract appends every `KEY=VALUE` line verbatim (never sourced, no shell transformation of values); deliberate bad samples fail closed — a missing contract file exits non-zero naming the artifact, a line without `=` exits non-zero naming the line, a value with a line break exits non-zero naming the key — and nothing is appended on failure; the script source carries no tool flag, threshold, or blocking token. green — the loader (POSIX sh, provider-tagged header). Verify: `pnpm test:py`, `pnpm lint:py`.

## 2. Workflow and wiring tests

- [x] 2.1 Workflow frame: red — new `test/gates/test_github_adapter_wiring.py` parses `.github/workflows/check.yml` (fails while it is absent) and asserts the frame: workflow-level permissions exactly `contents: read` with no job-level permissions, triggers `push` and `pull_request` only, no `pull_request_target` anywhere, no `secrets` context anywhere, a per-ref concurrency group with `cancel-in-progress: true`, `runs-on: ubuntu-24.04` pinned, and every checkout `persist-credentials: false`; each check also fails on an in-memory non-conforming sample. green — the workflow frame. Verify: `pnpm test:py`.
- [x] 2.2 Job-for-job parity: red — extend the suite: the seven jobs carry the GitLab template's names and identical commands (`pnpm lint`, the two `PYTHONPATH=ci python3 -m gates.…` preparations, `ci/run-secrets.sh`, `ci/run-iac.sh`, `ci/gates` digest guard, the grype-db pair), the `needs` edges mirror the template, `secrets-prepare` declares `BASELINE_COMMIT: ${{ github.event.pull_request.base.sha }}`, the workflow env block's image entries match `ci/tool-images.env` exactly with no image variable lacking a pinned entry, and no gate-policy token (`--severity`, `--exit-code`, `--fail-on`) appears inline. green — the seven jobs. Verify: `pnpm test:py`.
- [x] 2.3 Hosting and handoff: red — extend the suite: every job's image reference is an env reference (`container:` image or the runtime-invoked image of the D3 fallback), `secrets` and `iac` clear the image entrypoint when hosted as containers, `grype-db` invokes the pinned `ALPINE_IMAGE` through the container runtime with the workspace read-only and `reports/`, `.grypedb/`, `.tarball-cache/` read-write mounts, each preparation uploads its contract artifact and each gate downloads it by name and calls `ci/load-contract.sh` before its wrapper, and both SARIF uploads are `if: always()`. green — the full job bodies. Verify: `pnpm test:py`, `pnpm lint`.

## 3. Image-pinning rule covers the workflow

- [x] 3.1 Extend `ci/semgrep/pipeline-images.yml`: red — `test/gates/test_semgrep_rules.py` cases for GitHub-workflow samples: a bare-tag `container:` image is refused (the finding names the rule), a bare-tag image invoked through the runtime is refused, an env-referenced image passes, and a job key that merely contains the word `container` is not flagged. green — the workflow patterns in the rule. Verify: `pnpm test:py`, `pnpm lint:py`.

## 4. Workflow schema validation in the hook

- [x] 4.1 Add the `github-workflow-schema` pre-commit command to `lefthook.yml`: glob `.github/workflows/*.yml`, run `mise exec -- check-jsonschema --builtin-schema vendor.github-workflows {staged_files}` — the same pinned 0.39.0 tool the GitLab command uses. Verify: the command passes on `.github/workflows/check.yml` (`mise exec -- check-jsonschema --builtin-schema vendor.github-workflows .github/workflows/check.yml`) and fails closed on a deliberately malformed workflow sample, naming the offending keys.

## 5. Documentation

- [x] 5.1 Document the GitHub adapter in `README.md`: the check workflow's job-for-job parity, the loader and the contract handoff, the D3 hosting rule (container where the runner can host the pinned image, runtime fallback for musl/bases without a usable shell), the concurrency behavior and its documented deviation (no failure-cancels-all on GitHub), that no operator setting is required, and the two refresh procedures — action SHAs resolved against the official repositories, image digests now updated in three places (`ci/tool-images.env`, the GitLab root block, the workflow env block). Verify: every documented command runs as written.

## 6. Full verification

- [x] 6.1 Whole-suite check: `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm test:py` all green — report the real output of each.
- [ ] 6.2 Integration observation (CI-only wiring): the operator pushes the branch and one real GitHub run is observed — the seven jobs run, `secrets-prepare`'s contract reaches `secrets` and `iac-prepare`'s reaches `iac`, `grype-db` prefetches through the runtime fallback, the SARIF artifacts are downloadable, and a second push cancels the in-flight run. If the runner rejects a `container:` job for the Kingfisher or Trivy image, record the measured fact as an integration amendment, move that job to the D3 fallback, and re-freeze it in the wiring tests. The fail-closed paths of every new guard are already proven by the hermetic bad-sample cases of 1.1–3.1.

## Workflow follow-up

- Archive the change after the review requirements are satisfied and task 6.2's run confirms the wiring on the real platform.
- The remaining GitHub stages (`build`, `package`, `secure`) are separate later changes; their registry, promotion, and OIDC boundaries are fixed in design D11 and will follow the same adapter patterns this change measures.
- After archive, the `build-toolchain` main spec carries the two-adapter requirements; the wiring-test suite is the standing enforcement for any future workflow file.
