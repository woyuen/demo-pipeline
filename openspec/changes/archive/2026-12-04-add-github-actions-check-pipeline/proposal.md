# Proposal

## Why

The pipeline's logic already lives in provider-agnostic form — the Python
gate modules under `ci/gates/`, the POSIX-sh execution wrappers, the pinned
identities in `ci/tool-images.env`, and the pnpm command surface — and the
spec has required since the first adapter that wiring a second provider
touch none of it. The GitLab adapter works end to end, so the pipeline can
now prove that claim: the same gates, byte for byte, scheduled by GitHub
Actions. This change ports the `check` stage (lint, secrets, digest guard,
Grype database prefetch, IaC scan) as the first GitHub workflow; the
remaining stages follow in later changes once the adapter patterns are
measured on real runs.

## What Changes

- Add `.github/workflows/check.yml`: one job per `ci/templates/check.yml`
  job — `lint`, `secrets-prepare`, `secrets`, `check-digests`, `grype-db`,
  `iac-prepare`, `iac` — each running the same command the GitLab job runs
  (a pnpm script, a gate module through the pinned interpreter, or a
  committed wrapper), on the same digest-pinned images, with a `needs`
  graph mirroring the GitLab one. No gate flag, threshold, or exit-code
  mapping appears in the workflow.
- Least-privilege, fork-safe workflow: `permissions: contents: read` at
  workflow level, no write scope on any job, `push` and `pull_request`
  triggers only, and `pull_request_target` never used, so fork PRs run
  unprivileged with no repository secrets.
- Contract transport: GitLab injects dotenv reports natively; GitHub
  Actions has no equivalent, so the preparations' contracts
  (`reports/secrets.env`, `reports/iac.env`) travel as named artifacts and
  a new committed loader (`ci/load-contract.sh`) turns their single-line
  `KEY=VALUE` data into job environment variables — never sourced, failing
  closed on a missing or malformed contract, and carrying no gate policy.
- A job whose pinned image cannot host the GitHub runner's job shell
  (musl bases, bash-less images) runs that image through the container
  runtime on the pinned GitHub-hosted runner, with the wrappers executing
  inside it unchanged; images the runner can host run as `container:`
  jobs.
- Shared guards extended to cover the new adapter, not bypassed: the
  repository-owned Semgrep image-pinning rule also enforces the workflow's
  container references (Kingfisher still emits `reports/kingfisher.sarif`,
  Trivy `reports/trivy-iac.sarif`), the pre-commit schema check also
  validates `.github/workflows/*.yml` against the vendored GitHub-workflow
  schema (same pinned `check-jsonschema`), and a hermetic wiring-test suite
  asserts the workflow's thinness, image pins, permissions, and job parity
  the way `test_adapter_wiring.py` does for GitLab.
- Concurrency: a newer run on the same ref cancels the outdated one,
  mirroring the GitLab auto-cancel decision. GitLab's
  cancel-everything-on-first-failure has no GitHub equivalent and stays a
  documented, accepted deviation.
- Update `README.md` with the GitHub workflow section, its operator notes,
  and the action-SHA refresh procedure.

## Capabilities

### New Capabilities

None. The GitHub workflow is a second provider adapter over the same
gates; its requirements extend the capability that already owns provider
adapters, exactly as the GitLab pipeline requirements did.

### Modified Capabilities

- `build-toolchain`: generalize the provider adapter boundary to the
  per-provider adapter pair (GitLab root + templates, GitHub workflow) and
  allow the shared guards and provider-plumbing helpers to be extended
  when a provider is wired; add the GitHub check-stage requirements —
  job-for-job parity with the GitLab template, least-privilege fork-safe
  token, contract loading as data, digest-pinned job containers with the
  container-runtime fallback, workflow schema validation before commit, and
  run concurrency; extend the image-digest and schema-validation
  requirements to cover both adapters.

## Impact

- New files: `.github/workflows/check.yml` (adapter only),
  `ci/load-contract.sh` (provider-plumbing loader, no gate policy),
  `test/gates/test_github_adapter_wiring.py`.
- Modified: `ci/semgrep/pipeline-images.yml` (adds GitHub-workflow
  container patterns to the existing rule), `lefthook.yml` (adds the
  GitHub-workflow schema command), `README.md`.
- Reused unchanged, byte for byte: `ci/gates/` modules, `ci/run-secrets.sh`,
  `ci/run-iac.sh`, `ci/install-grype.sh`, `ci/grype-db.sh`,
  `ci/baseline-commit.sh`, `ci/lib.sh`, `ci/tool-images.env`, the pnpm
  command surface, the local hooks' gate entry.
- No production code, no API route, no product behavior, no registry, no
  secrets, no new tool image or tool version pin; every existing gate keeps
  its blocking policy and its artifacts.
- Out of scope (explicitly not covered): the `build`, `package`, and
  `secure` stages on GitHub (later changes, once this adapter's patterns
  are measured on real runs); GitHub Container Registry, GHCR promotion,
  and OIDC token exchange (the references' OIDC and promotion material
  informs those changes; none of it is wired here); any repository secret;
  self-hosted runners; workflow reusability features (workflow_call,
  reusable templates); and any change to gate logic, verdicts, or blocking
  policy.
