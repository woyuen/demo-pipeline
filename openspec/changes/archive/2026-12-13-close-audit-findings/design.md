# Design

## Context

See `proposal.md` — the 2026-12-13 audit retained four pipeline findings.
Three touch acquisition integrity and gate surface; one is missing test
coverage on gate infrastructure. The current release-asset machinery has two
verification paths in `ci/common/tools/lib.sh`: `committed_release_asset`
(regctl, cyclonedx-cli — bytes verified against a digest committed in
`ci/common/tools/tool-versions.list`, never fetched at runtime) and
`cached_release_asset` (Grype, Syft, Cosign, cdxgen — bytes verified against
each release's published checksums file, fetched fresh over the same channel
as the asset). The SAST rule-set builder (`ci/common/gates/semgrep_rules.py`)
computes the fetched tarball's sha256 and records it in its cache stamp
without ever comparing it to anything committed. Neither adapter runs
`pnpm typecheck`. Four gate-infrastructure wrappers
(`baseline-commit.sh`, `lint-py.sh`, `test-py.sh`, `py-tool.sh`) have no
pytest coverage, while every other wrapper and gate module does.

## Goals / Non-Goals

**Goals:**

- One integrity model for every non-image tool: committed asset digests,
  verified in-repo, never against anything fetched at runtime.
- A byte-level pin for the SAST rule-set tarball, enforced at every rebuild —
  CI and local alike, since both rebuild through the same gate module.
- The whole compilation universe (`src/`, `test/`, `vitest.config.ts`)
  type-checked inside the lint job's CI gate on both adapters, not only by
  bypassable local hooks.
- Hermetic, mutation-checked pytest coverage for the four untested wrappers,
  with the verdict-chain property (exit-code propagation) asserted.

**Non-Goals:**

- No new tool, no version bump, no image digest change: every container image
  reference keeps its tag plus sha256 digest from the single source
  `ci/common/tools/tool-images.env`, untouched. Node stays 26.13.1.
- No change to the local/CI Semgrep and Kingfisher image parity: the local
  hooks keep running mise-pinned semgrep 1.187.0 and kingfisher-bin 2.6.0 at
  the same versions as the CI images; those pins are untouched.
- No OIDC trust is introduced or altered: the registry chains keep the
  per-job credentials (the documented platform constraint that keeps Cosign
  keyless out of scope); signing stays the in-job ephemeral key pair.
- The audit's below-threshold notes (named guards for consumed contract
  variables, `CI_REGISTRY_TLS_DISABLED`, the grype-db presence probe,
  pip `--require-hashes`) stay out, as recorded in the proposal.
- apk runtime-library staging for cdxgen/cyclonedx-cli stays a tracking pin
  (packages carry no digests — the documented exception); this change pins
  the release assets only.

## Decisions

### D1 — One committed-digest release path; `cached_release_asset` is deleted

`tool-versions.list` gains `GRYPE_SHA256`, `SYFT_SHA256`, `COSIGN_SHA256`,
`CDXGEN_CBOM_SHA256` beside the existing `CYCLONEDX_CLI_SHA256` and
`REGCTL_SHA256`; the four installers call `committed_release_asset`, which
already reads any `NAME_SHA256` entry through the generic `tool_digest()`
helper — no new lib.sh machinery, only entries and call-site switches. With no
caller left, `cached_release_asset` is deleted: one uniform release path
(KISS), and the runtime checksums-file fetch disappears from every installer.

- **Why:** a release's published checksums travel over the same channel as
  the asset, so they prove transport integrity at best; a compromised origin
  (or a network position that serves both) serves a consistent pair. The
  committed digest is verified in-repo and changes only through review.
- **Alternatives rejected:** (a) keep publisher-side checksums *and* add
  committed digests — the committed digest subsumes the check; two paths to
  maintain for zero added assurance; (b) fall back to the checksums file when
  a digest entry is missing — a missing pin must fail closed, never downgrade;
  (c) rely on TLS alone — transport is not origin.
- **Digest resolution procedure (the README refresh section extends to it):**
  at the bump, fetch the release's checksums file out-of-band at review time,
  resolve the asset's sha256, and commit it beside the version — the same
  ceremony `REGCTL_SHA256` already documents. After that, nothing fetches a
  checksum at runtime; a wrong recorded digest fails closed on the first
  install (verification, never trust).

### D2 — The rules tarball gains a compared pin: `SEMGREP_RULES_SHA256`

`ci/common/semgrep/semgrep-rules.list` gains `SEMGREP_RULES_SHA256` (the
pinned tarball's sha256 beside the existing revision `SEMGREP_RULES_SHA`);
`RulesConfig` carries it as a mandatory field, and `fetch_and_extract`
compares the fetched bytes' digest against it, failing closed and naming the
pin. The `.ok` stamp is unchanged: its `tarball_sha256` field now equals the
committed pin instead of an unchecked observation.

- **Why:** the revision sha in the archive URL is a reference, not a
  checksum; the builder already computes the digest (it stamps it), so
  comparing it is the smallest possible change. Both CI and the local hooks
  rebuild through this one module, so the single pin covers both for free.
- **Alternatives rejected:** (a) commit the filtered `rules.json` instead of
  downloading — upstream rule fixes would become manual merges and the
  rule-set cache semantics would change; (b) trust TLS — same origin argument
  as D1.

### D3 — The type check joins the lint job (user decision 2026-12-13)

The lint job's script set gains `pnpm typecheck` on both adapters: on GitLab
a second script line in the `lint` job of `ci/gitlab/check.yml` (`extends:
.node`, `needs: []` — unchanged), on GitHub a second `run` step in the `lint`
job of `.github/workflows/analysis.yml` (same Node container, same
`node-setup` composite, same `contents: read` grant — the grants map is
untouched). The repo already runs two command-surface checks in one job: the
`gate-logic` job chains `lint-py.sh` and `test-py.sh` — this decision follows
that precedent, and the duration-optimization theme: no extra Node job
bootstrap for a second `tsc` invocation the lint job can carry.

- **Why this shape:** the lint job is a cheap start-time job that already
  pays the Node install; adding one `tsc` run costs no new job and no new
  token grant. On GitLab a failing job cancels the whole pipeline
  (`on_job_failure: all`), so no promotion edge is needed; on GitHub the
  lint job already lives in the analysis cluster the promotion needs.
- **Trade-off accepted:** a type failure surfaces under the lint job's name
  rather than a dedicated job's — coarser verdict attribution; the failing
  step's log names `pnpm typecheck`, and the wiring suites keep the two
  commands as distinct entries of the job's command set.
- **Alternatives rejected:** (a) a standalone `typecheck` job — cleaner
  attribution, but a whole extra Node job (bootstrap, store, runner slot)
  for one command; (b) folding it into the `test` job — the same capacity
  argument against a heavier job; (c) relying on the local hooks only —
  bypassable, which is the audit's finding.

### D4 — Hermetic tests for the four wrappers, mutation-checked

Two new pytest files in `ci/common/gates/tests/`, both at the suite's
established unit level (sandboxed `PATH`, stub tools, no network, no
wall-clock — the `test_residual_shell.py` pattern):

- `test_baseline_commit.py`: a stub `git` on the sandboxed `PATH`. Asserts
  the `CI_MERGE_REQUEST_DIFF_BASE_SHA` passthrough is verbatim, a resolvable
  trunk prints the merge-base, an unresolvable trunk prints nothing (the
  scan-everything direction) with the documented note on stderr and exit 0.
  Garbage baselines are already rejected downstream by `require_git_sha`
  (covered by `test_contracts.py`).
- `test_python_tooling_helpers.py`: a stub `python3`/`pip` that materializes a
  fake venv with stub `ruff`/`pytest`. Asserts the verdict chain — a stub
  tool exiting non-zero makes `lint-py.sh`/`test-py.sh` exit the same
  non-zero (the property the gate-logic job's verdict rides), the missing-
  `TOOL` usage error exits 2, and `py-tool.sh` installs from the pinned
  `requirements.txt` before exec.

All are script-unit behaviors, so they live at the unit level; the
pipeline-level integration of these wrappers is already enforced structurally
by the two adapter wiring suites (jobs and commands, entry-for-entry) and by
CI itself. Per the project's gate-task rule, each test increment includes a
deliberate-mutation run: break the wrapper (drop the `exec`, swallow the
exit code, print a wrong baseline), watch the new test fail, restore, watch
it pass — the red-green proof for coverage-only work.

### Provider adapter boundary (what this change touches)

- **Provider-specific:** `ci/gitlab/check.yml` and
  `.github/workflows/analysis.yml` — the lint job's script set on each
  adapter — plus the two wiring suites' expected command sets they keep in
  parity. The grants map is unchanged.
- **Provider-agnostic:** the pnpm command surface (`pnpm typecheck`),
  `ci/common/tools/lib.sh` and the four installers, `tool-versions.list`,
  `semgrep_rules.py` + `semgrep-rules.list`, and the new tests.

## Risks / Trade-offs

- [The four asset digests and the rules-tarball digest must be resolved
  once, from the real releases, when the change lands] → an apply-time
  operator-style step with the D1 procedure; a mis-recorded digest fails
  closed on the first run rather than installing.
- [Upstream could repackage a GitHub archive tarball for the same commit
  sha] → the pin fails closed and forces a reviewed digest refresh; the
  refresh procedure documents this as the intended behavior, not a break.
- [Deleting `cached_release_asset` changes every installer's failure
  mode] → the hermetic installer tests (stub `wget`/`sha256sum`) prove the
  committed-digest path fails closed on mismatch and on a missing entry
  before the deletion lands; `pnpm test:py` is the named verification.
- [The lint job grows a second command] → the container and the cached pnpm
  store are already paid, so the marginal cost is one `tsc` run inside a
  start-time job that stays parallel with the others; a type failure now
  surfaces under the lint job's name — the accepted trade-off of D3.
- [Trade-off accepted:] every future tool version bump now resolves and
  commits a new digest — more ceremony than trusting upstream checksums.
  That ceremony is the point: an explicit, reviewable change, per the
  project's digest-refresh rule.

## Migration Plan

Purely additive plus one deletion, each step red-green verified through
`pnpm test:py` (and `pnpm lint:py`); no pipeline ordering changes, no image
changes, no product code. Rollback is reverting the commit; the committed
digest entries are inert data until their installers read them.
