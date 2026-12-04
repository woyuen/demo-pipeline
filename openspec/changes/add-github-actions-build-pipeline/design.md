# Design

## Context

See `proposal.md` — Why, and `specs/build-toolchain/spec.md` — Requirements.
The existing state this design builds on:

- The GitHub check workflow (`.github/workflows/check.yml`, archived change
  `2026-12-04-add-github-actions-check-pipeline`) works end to end. Its
  measured facts carry over and are treated as platform constants here: the
  runner drives `run:` steps with bash and cannot host musl/based images as
  job containers; the platform rejects the `env` context in
  `jobs.<id>.container.image`; dotenv contracts must travel as named
  artifacts loaded as data by `ci/load-contract.sh`.
- The GitLab build stage (`ci/templates/build.yml`) runs seven jobs —
  `build`, `test` (Node), `gate-logic` (Python wrappers), `sast-prepare` →
  `sast`, `sca-prepare` → `sca` — where `sca-prepare` declares
  `needs: [grype-db]` against the check stage's prefetch job in the same
  pipeline. GitHub Actions has no cross-workflow `needs`.
- Gate logic is provider-agnostic and hermetically tested: `ci/gates/sast.py`
  and `ci/gates/sca.py` (preparations) write the dotenv contracts the
  execution wrappers `ci/run-sast.sh` and `ci/run-sca.sh` consume; the
  wrappers hold no policy. None of it changes in this change.
- Single source of image identity: `ci/tool-images.env`. The workflow
  consumes four already-pinned entries, byte for byte:
  `NODE_IMAGE` `node:26.13.1-bookworm-slim@sha256:0042e17d…98c9`,
  `PYTHON_IMAGE` `python:3.13-slim@sha256:168d3a5…82a7`,
  `SEMGREP_IMAGE` `semgrep/semgrep:1.187.0@sha256:0c8dfa7…3e062`,
  `ALPINE_IMAGE` `alpine:3.24.2@sha256:294b68…77e6`. Node is LTS major 26,
  pnpm 12.21.0, Grype 0.122.1 (`ci/tool-versions.list`), PyYAML 6.0.3-r0
  (the Semgrep image's Alpine repositories). No new image, no new pin, no
  new action: the four SHA-pinned actions of the check workflow
  (`actions/checkout`, `actions/upload-artifact`,
  `actions/download-artifact`, `actions/cache`) are reused at the same
  resolved SHAs.

## Goals / Non-Goals

**Goals**

- One GitHub workflow mirroring the GitLab build stage job-for-job, with
  byte-identical gate commands, the same pinned images, and zero gate logic
  in the YAML.
- The cross-stage `grype-db` dependency preserved as a real, fail-closed
  `needs` edge on the second provider.
- Every existing guard (wiring suite, image-pinning rule, schema validation)
  covering the new file exactly as it covers the first.

**Non-Goals (design-level)**

- No new gate, tool, image, action, or blocking policy — nothing about
  verdicts is re-decided; the change reuses what exists.
- No `package`/`secure` stages, no GHCR, no OIDC, no repository secrets
  (boundary already fixed in the check change's design D11).
- No workflow_call/reusable-workflow indirection, no matrix builds, no
  third-party actions.

## Decisions

### D1. Adapter boundary: one more workflow file, job-for-job mirror

Provider-specific files: `.github/workflows/build.yml` (new), beside
`check.yml` and the provider-plumbing `ci/load-contract.sh`. Provider-agnostic
and reused unchanged: `ci/gates/sast.py`, `ci/gates/sca.py`,
`ci/run-sast.sh`, `ci/run-sca.sh`, `ci/install-grype.sh`, `ci/grype-db.sh`,
`ci/semgrep-rules.sh`, `ci/load-contract.sh`, `ci/lib.sh`,
`ci/tool-images.env`, `ci/tool-versions.list`, the pnpm scripts. The workflow
mirrors `ci/templates/build.yml` job-for-job (the seven names, the same
commands, the same dependency edges plus D4's prefetch twin). *Rejected:*
merging both stages into one workflow file (breaks the one-workflow-per-stage
mirror the check change fixed, and folds two concurrency groups into one);
chaining workflows with `workflow_run` (couples the build stage to the whole
check run's conclusion, destroys the parallel start of the analysis gates,
and expresses no per-job edge); per-job workflow files and generated adapters
(already rejected in the check change's D1).

### D2. Images: the literal pinned references, enforced by the suite

No `env:` block; every image reference — in `container:` jobs and in the
runtime invocations alike — is the literal `tag@sha256` entry of
`ci/tool-images.env` (the four entries named in Context), enforced
entry-for-entry by the parameterized wiring suite (D9). The local gate entry
(`ci/gates/local.py`) chains the same SAST preparation and wrapper against
the same `SEMGREP_IMAGE` digest from the same file, so local, GitLab, and
GitHub can never drift; this change adds a third consumer of that single
source, not a second source. A digest refresh now touches four places —
`ci/tool-images.env`, the GitLab root `variables:` block, `check.yml`, and
`build.yml` — in one reviewable change; the README names them.
*Rejected:* the `vars` context, runtime parsing of the env file (both
already rejected in the check change's D2).

### D3. Container hosting per job: `container:` where measured, runtime fallback where measured

Carried over from the check workflow's measured forms, applied to the new
jobs:

- `build`, `test`: `container:` jobs on `NODE_IMAGE` — the form `lint`
  already runs in, with the identical Node setup steps (D8).
- `gate-logic`, `sast-prepare`, `sca-prepare`: `container:` jobs on
  `PYTHON_IMAGE` — the form the check preparations already run in.
- `sast`: the Semgrep image is Alpine-based (measured on GitLab: pip is
  PEP-668-blocked, `apk` is the intended path), so it is musl without bash
  and cannot host the runner's job shell — the same measured platform fact
  that put `grype-db` on the fallback. The job runs on the pinned runner and
  invokes the same pinned image through the container runtime with the
  entrypoint cleared, the workspace mounted read-only, `reports/` mounted
  read-write over it (pre-created and `chmod 0777` so the image's own user
  writes the SARIF through the mount), the contract variables
  (`SAST_SCAN_ARGS`, `SAST_BLOCKING`) passed in by name, and the committed
  wrapper chained inside unchanged:
  `sh -c 'apk add --no-cache "py3-yaml=${PYYAML_VERSION}" && ci/run-sast.sh'`
  — the exact twin of GitLab's `before_script` + `script` pair
  (`PYYAML_VERSION: "6.0.3-r0"`, the same tracking pin: a package is not an
  image and carries no digest). The container runs as the image's default
  user so `apk` works; the runner-side upload reads the report after.
- `sca`: the `grype-db` fallback shape exactly — pinned `ALPINE_IMAGE` run
  as the runner's uid with grype installed through a writable bin mount
  (`/usr/local/bin` is empty in the pinned base and already on its PATH),
  `.grypedb/`, `.tarball-cache/`, and `reports/` pre-created runner-owned and
  mounted read-write over the read-only workspace, the environment plumbing
  (`GRYPE_DB_CACHE_DIR`, `TARBALL_CACHE_DIR`) and the contract variables
  (`SCA_ARGS`, `SCA_SELECT_CATALOGERS`) passed in by name, and the committed
  scripts chained inside unchanged: `ci/install-grype.sh && ci/run-sca.sh`.

Every form is frozen by the wiring tests after the first real run measures
it (D10's amendment path). *Measured amendment, first real run 2026-12-04:*
the `sast` fallback mounts the rule-set cache `.semgrep-cache/` read-write
over the read-only workspace (pre-created runner-owned) beside `reports/` —
`ci/semgrep-rules.sh` builds the rule set inside the workspace
(`ci/gates/semgrep_rules.py`), which the read-only mount must not swallow;
the directory is gitignored and excluded from the SCA scan. *Rejected:* a derived image with bash baked in,
`gcompat`-style patching, abandoning the pinned base (all rejected in the
check change's D3 — they break the pinned identity).

### D4. The prefetch twin: the cross-workflow `grype-db` need made real

GitHub Actions expresses `needs` only within one workflow run; the check
workflow's `grype-db` job cannot be a need of the build workflow's jobs.
The workflow therefore declares its own `grype-db` job — the identical twin
of the check workflow's: the same committed script
(`ci/install-grype.sh && ci/grype-db.sh` inside the pinned Alpine image), the
same cache keys, the same measured accommodations — and the build chain
declares its needs against it: `sca-prepare` needs `[grype-db]`, `sca` needs
`[grype-db, sca-prepare]`. This is the one deliberate deviation from strict
job-for-job parity (eight jobs, not seven), documented beside the check
change's concurrency deviation. The cost is bounded: the twin shares the
cache keys, `ci/grype-db.sh` owns the 18-hour stamp, and a fresh cache makes
the twin a restore-plus-early-exit; only the very first run may see the two
workflows prefetch in parallel once. The fail-closed chain survives intact:
a failed prefetch fails the build workflow before the SCA jobs run.
*Rejected:* relying on the cache the check workflow saves (no `needs` edge —
the spec's declared-need requirement would be unenforceable, and on a first
run `sca-prepare` would fail closed on a database that does not exist yet);
`workflow_run` chaining (see D1); merging both stages into one workflow.

### D5. Contract transport and baseline: the check workflow's forms, unchanged

`sast-prepare` and `sca-prepare` upload `reports/sast.env` /
`reports/sca.env` as the named artifacts `sast-contract` / `sca-contract`
(`if-no-files-found: error`); the consuming jobs download by name and call
`ci/load-contract.sh`, which appends the single-line `KEY=VALUE` data to
`$GITHUB_ENV` — never sourced, failing closed on a missing or malformed
contract. No new plumbing. `sast-prepare` declares
`env: BASELINE_COMMIT: ${{ github.event.pull_request.base.sha }}`, the twin
of GitLab's `$CI_MERGE_REQUEST_DIFF_BASE_SHA` declaration; on push events
the expression is empty and the scan covers the full history, with
over-coverage (the target branch head, not the merge-base) accepted in the
safe direction, exactly as the check design's D5 accepted it.

### D6. Frame: least privilege, pinned runner, pinned actions, per-workflow concurrency

Workflow-level `permissions: contents: read`, no job-level permissions,
`push` + `pull_request` only, no `pull_request_target`, no `secrets`
context, `runs-on: ubuntu-24.04` pinned, and
`concurrency: { group: "${{ github.workflow }}-${{ github.ref }}",
cancel-in-progress: true }` — `github.workflow` is the workflow name
(`build`), so the group is distinct from the check workflow's per-ref group
and both auto-cancel independently. The four actions reuse the exact SHAs
the check workflow resolved (`actions/checkout@3d3c42e…`,
`actions/upload-artifact@cf430e0…`, `actions/download-artifact@9000827…`,
`actions/cache@55cc834…`), every checkout `persist-credentials: false`.
No new action is introduced. *Rejected:* everything the check change's D6
already rejected (write scopes, `pull_request_target`, tag references).

### D7. Evidence: published even on failure, named per gate

`sast` uploads `reports/semgrep.sarif` and `sca` uploads
`reports/grype-sca.json` + `reports/grype-sca.sarif`, both with
`if: always()` and `if-no-files-found: ignore` — the twin of GitLab's
`artifacts: when: always`, so a failing gate keeps its evidence. The
preparations and the `grype-db` twin publish no artifacts, exactly as their
GitLab counterparts. `build`, `test`, and `gate-logic` publish nothing: the
GitLab jobs declare no artifacts either — the compiled `dist/` is gate
evidence only; the image build recompiles inside its own job.

### D8. Node and Python jobs: the shared setups, inlined twins

`build` and `test` inline the identical Node setup the check workflow's
`lint` runs (the `.node` twin): `npm install --global pnpm@12.21.0`,
`PNPM_STORE_DIR: .pnpm-store`, `pnpm config set store-dir`, frozen `pnpm ci`,
and the store cache keyed on `pnpm-lock.yaml` — then `pnpm build` / `pnpm
test`. `gate-logic` runs on `PYTHON_IMAGE` and chains `ci/lint-py.sh &&
ci/test-py.sh`, the wrappers that bootstrap the pinned virtualenv from
`requirements.txt`, installing no Node dependencies. No reusable-step
indirection (rejected in the check change's D6).

### D9. Wiring suite: one parameterized core, two (workflow, template, job-set) descriptors

`test/gates/test_github_adapter_wiring.py` becomes a parameterized core
over descriptors — `check.yml` against `ci/templates/check.yml` with its
seven jobs, `build.yml` against `ci/templates/build.yml` with its seven
jobs plus the prefetch twin — with every existing check unchanged in
meaning: frame (permissions, triggers, no `pull_request_target`, no
`secrets` context, concurrency, pinned runner, `persist-credentials:
false`), job-for-job parity (names, identical commands, `needs` edges),
image parity entry-for-entry against `ci/tool-images.env`, single `ci/` call
per gate step, no policy token inline, and — new for this change — the
database consumers' prefetch needs. Each check keeps its in-memory
non-conforming-mutation exercise for both descriptors, so a weakened check
cannot hide behind the other document. The extraction is the project's own
rule applied, not a premature abstraction: the second caller now exists.
The repository-owned Semgrep image-pinning rule and the lefthook
`github-workflow-schema` command already glob `.github/workflows/*.yml`;
the new file's forms (a `container:` literal, runtime-invoked literals) are
the same shapes the rule already matches in `check.yml`, so no extension is
expected — the verification task proves it and extends the rule only on a
demonstrated gap.

### D10. Testing strategy

- **Unit (hermetic, `pnpm test:py`):** none added — no new `ci/` script
  exists in this change; the loader, the gate modules, and the prefetch
  script keep their existing suites.
- **Integration (hermetic, `pnpm test:py`):** the parameterized wiring
  suite (D9) is the change's own test surface; it parses the committed
  workflow files offline and fails on in-memory non-conforming mutations.
- **E2E (not hermetic, by definition):** one real run on GitHub (the
  operator pushes the branch) proves the wiring — the hosting forms per D3,
  the artifact handoffs, the twin's cache reuse, the evidence downloads,
  and a second push canceling the in-flight run. The hermetic suite proves
  the fail-closed paths; the run proves the plumbing, the same split the
  check adapter used. If the runner measures a hosting form differently
  than D3 predicts, the amendment is recorded and the wiring tests
  re-freeze it (the twin of the check change's task 6.2 amendment path).

### D11. OIDC: boundary unchanged, nothing wired

The build stage authenticates nothing: no `id-token` permission, no
registry reference, no secret. The OIDC exchange for the later GitHub
stages stays fixed at the boundary the check change's D11 declared; nothing
here moves it.

## Risks / Trade-offs

- [The runner hosts the Semgrep image (or refuses another D3 `container:`
  form)] → measured at the first real run; the wiring suite freezes whatever
  the run measures, and the amendment is recorded in the change, the twin
  of the check change's measured accommodations.
- [The two workflows' prefetch jobs race on the shared cache keys] →
  benign by platform semantics (a save is skipped when the exact key
  exists); the 18-hour stamp in the committed script decides download vs
  reuse; worst case one redundant download, once, on the very first run.
- [The `apk` PyYAML version drifts out of the image's repositories] → it
  is a tracking pin riding as a workflow variable exactly as GitLab's does;
  a bump is an explicit reviewable change, and the digest-pinned image
  itself never moves.
- [Adapter logic creeps into the workflow over time] → the parameterized
  wiring suite and the no-inline-policy token scan run in every pre-push
  and CI gate pass, for both workflow files.
- [A workflow image reference drifts from `ci/tool-images.env`] → the
  entry-for-entry wiring test fails closed on the drift.
- [Push and pull_request double-run open PRs] → accepted with the check
  workflow, bounded by the per-ref concurrency group.

## Migration Plan

1. Red-green the parameterized wiring suite: refactor the module over the
   check descriptor (all tests green), add the build descriptor (red while
   `build.yml` is absent), then grow the checks in the task order — frame,
   parity, needs, hosting, handoff, evidence.
2. Write `.github/workflows/build.yml` to turn the suite green; verify the
   Semgrep image-pinning rule and the lefthook schema command against the
   new file, extending a pattern only on a demonstrated gap.
3. Update `README.md`: the build workflow's parity, the prefetch-twin
   deviation, the unchanged operator notes, and the four-place digest
   refresh.
4. Full suite (`pnpm lint`, `lint:py`, `typecheck`, `test`, `build`,
   `test:py`) plus one observed GitHub run; record measured hosting
   amendments and re-freeze the wiring tests.
5. Rollback: a single `git revert` — no gate logic, no product, no
   GitLab-pipeline change; both workflows coexist at every step.

## Open Questions

- None open for the design: the frame, contract, image, and fallback
  decisions reuse measured platform facts; the prefetch twin is a
  deliberate documented deviation confirmed with the user. The remaining
  observation is the first real run's confirmation of the D3 hosting
  forms, with the amendment path fixed in D10.
