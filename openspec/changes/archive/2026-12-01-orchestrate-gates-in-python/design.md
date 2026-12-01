# Design

## Context

The migration of 2026-11-29 gave every gate the shape preparation (Python,
`ci/gates/*.py`) → contract (dotenv artifact) → wrapper (`ci/run-*.sh`), but
the computation stayed split: preparations validate inputs and write loose
values (`SECRETS_BLOCKING`, `TRIVY_BLOCKING_SEVERITY`, `TRIVY_SKIP_DIRS`,
`PROMOTE_STAGED_REF`, …), while the wrappers re-validate the same inputs in
shell, re-default policy inline, assemble tool argv, and in places compute
outright (the secrets wrapper parses the ignore file with `sed`; the
promotion wrapper re-extracts the staged digest with `sed`). The baseline is
resolved by an inline command substitution in two provider templates and two
hook lines. Three measured constraints shape the fix:

- `PYTHON_IMAGE` (`python:3.13-slim`) carries no git — a merge-base cannot
  be computed in a preparation job. The archived design already treats
  per-image tool availability as a first-class constraint (the Semgrep rule
  set is "built where the tool runs" for exactly this class of reason).
- The pinned `aquasec/trivy` image ships no jq, so a severity-filtered
  verdict must ride `--exit-code 1` passes; evidence passes stay separate.
- Dotenv contracts are single-line `KEY=VALUE`: an argv must be encoded as
  one line per key, and whatever cannot be encoded safely must fail the
  preparation rather than corrupt the invocation.

## Goals / Non-Goals

**Goals:**

- One orchestrator: every preparation computes the complete tool argv;
  wrappers hold zero validation.
- One copy of every policy: defaults live in Python only (`ci/lib.sh`'s dead
  Trivy section disappears).
- A declarative adapter: every gate job's script is a bare wrapper call;
  the baseline arrives as a declared variable.
- Fail-closed preserved everywhere: the mapping table in D1 is the
  acceptance proof, checked at every group boundary.

**Non-Goals:**

- No new tool, image, provider, pin, or dependency (D8).
- No change to the sign driver's command sequence, to report paths, or to
  the promotion evidence audit.
- No change to local baseline resolution (the lefthook pre-push
  substitution stays).

## Decisions

### D1. The preparation computes; the wrapper trusts

Input validation happens exactly once, in the preparation that runs first.
Bash keeps only what exists solely at execution: mapping the tool's exit
code into the verdict, recording evidence, and verifying fresh output. Every
check removed from a wrapper is already caught earlier — this table is the
acceptance proof against "weakening a gate to get green":

| Check removed from a wrapper | Still caught where |
| --- | --- |
| ignore file missing/unreadable (secrets, sca, iac, container-scan) | preparation `_require_ignore_file` (exists in each module) |
| vulnerability db missing (sca, container-scan) | preparation `_require_database` (exists) |
| registry credentials missing (build, promote, scan, sbom, sign) | preparation `_REQUIRED_ENV` / `_require_credentials` (exist) |
| Dockerfile missing (build) | preparation Dockerfile check (exists) |
| malformed baseline SHA | preparation `require_git_sha` (exists) |
| all-zero baseline | preparation, new shared `resolve_baseline` (the spec scenario existed; `require_git_sha`'s `[0-9a-f]{7,64}` accepts 40 zeros) |
| staging push digest not sha256 (build) | consumers: `container_scan` and `docker_promote` preparations both `require_sha256_digest("IMAGE_DIGEST")` — the pipeline fails closed one preparation later, naming the key |
| retained push digest not sha256 (promote) | subsumed by the retained-vs-`PROMOTE_STAGED_DIGEST` comparison (garbage never equals a valid digest) |
| VEX file missing (trivy gates) | preparation `_vex_file` (exists) |
| contract key absent | by design: the tool's own usage error fails closed (unsupported invocation) |

*Rejected:* keeping the wrapper re-checks as defense in depth — a second
implementation of one policy in another language is a divergence waiting to
happen, and the preparation already runs in the same pipeline before the
tool job.

### D2. Uniform wrapper shape; `set -f` is mandatory

```sh
#!/bin/sh
# <Gate> execution wrapper: consumes the argv the preparation computed.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # argv strings carry glob tokens (*.md,
set -- $GATE_ARGS           #  .semgrep-cache*): no pathname expansion.
exec tool "$@"             # + rc mapping / evidence recording where needed
```

`set -f` is load-bearing: computed argv values contain `*` tokens
(`--skip-files *.md`, `--skip-dirs .git,…,.semgrep-cache*,…`,
`--exclude *.md`). Today's unquoted expansions survive only because no file
happens to match those patterns. A missing tool still fails closed (`set -eu`
exits 127); a wrapper invoked without its contract fails on the tool's own
usage error. `mktemp` verdict files disappear (D4).

*Rejected:* granular contract keys reassembled into flags inside the wrapper
— policy would creep back into bash one flag at a time.

### D3. Baseline: a declared variable in CI, the script unchanged locally

The adapter maps the platform's diff base onto the preparation jobs as a
`variables:` entry — translation is the adapter's native job:

```yaml
secrets-prepare:
  variables:
    BASELINE_COMMIT: $CI_MERGE_REQUEST_DIFF_BASE_SHA   # empty outside MRs
```

Non-MR pipelines resolve no baseline and scan everything. Locally,
`ci/baseline-commit.sh` stays exactly as it is, injected inline by the
lefthook pre-push lines. A new shared `resolve_baseline(name, value)` treats
an empty or all-zero value as absent (full scan) and otherwise applies the
git-object-id check — implementing the "All-zero commit id is never a
baseline" scenario that no code enforced today.

Coverage note: today's trunk merge-base resolves to `HEAD` itself (the
checkout at the pushed tip makes `origin/main` equal `HEAD`), i.e. an empty
diff scanned as a pass. Full scan on non-MR pipelines is the fail-safe
direction; the spec delta records it.

*Rejected:* installing git into `PYTHON_IMAGE` to preserve the CI-side
merge-base — an unpinned runtime package install, the very pattern the
archived design rejected for the rules fetcher, bought solely to keep a
fallback that was already best-effort on shallow checkouts.

### D4. Trivy trio: one argv key per pass; the verdict pass discards stdout

Each preparation keeps its validations and computes three per-pass keys
(`SCA_VERDICT_ARGS`, `SCA_JSON_ARGS`, `SCA_SARIF_ARGS`; likewise
`IAC_*`, `IMAGE_*`). The verdict pass carries `--severity <sev>
--exit-code 1`; its `--format json` output goes to stdout, discarded by the
wrapper (`>/dev/null`) — `mktemp` and the `trap` disappear. The JSON and
SARIF passes carry their `--format`/`--output` pair. Credentials stay in the
job environment: the wrapper prefixes `TRIVY_USERNAME`/`TRIVY_PASSWORD` on
each call — env plumbing, not validation. The final blocking message names
the gate and report; the severity value lives in the argv.

*Rejected:* one shared argv key with bash-side pass assembly (the severity
filter and the outputs are policy, and a second Python verdict job would add
a job to the critical path for no coverage gain).

### D5. Buildah duo: composed references, consumer-validated digests

The build preparation composes `BUILD_STAGING_REF` (`<image path>:staging`);
`BUILD_IMAGE_PATH` folds into it (single consumer verified). The promotion
preparation composes `PROMOTE_STAGED_DIGEST` (the digest it already
validates inside `PROMOTE_STAGED_REF`), replacing the wrapper's `sed`
extraction. The push-digest format greps disappear: the consuming
preparations already validate `IMAGE_DIGEST` as a sha256 identity, so a
malformed push result fails the pipeline one preparation later, naming the
key, and the retained-vs-staged comparison subsumes the promote-side format
check. The comparison itself stays in the wrapper — the retained digest
only exists at execution.

*Rejected:* keeping the build-side digest grep — producer-side duplication
of a check the authoritative consumer already performs.

### D6. The sign driver: a declared exception

`ci/run-sign.sh` keeps its single-job command sequence (the ephemeral key
must never cross a job boundary — archived design D6): only the input block
(contract-value presence, credentials presence, `command -v cosign`) is
stripped. The fetched-attestation-bundle check stays: it verifies what the
registry just returned, which exists only at execution. The spec delta's MAY
clause makes this contract-honest instead of leaving it as an unexplained
gap between comment and code.

### D7. SAST: partial by necessity, honest about why

`SAST_SCAN_ARGS` carries the committed `--config`, the `*.md` exclusion, the
output flags, `--error` when blocking, `--baseline-commit <sha>` when a
baseline resolves, and the scan targets (default `.` covers CI; the local
entry passes the staged paths into the preparation). The generated rule set
stays in the wrapper: `ci/semgrep-rules.sh` needs
curl/tar/sha256sum/python3+PyYAML at the execution image. The current
wrapper comment ("needs git and PyYAML") conflates two scripts — git was only
ever `baseline-commit.sh`'s need, and it no longer runs in that job; the
comment is corrected with the rewiring. The wrapper's empty-rules check
stays: it validates the output of its own builder, per D1's fresh-output
principle.

### D8. Pins, adapter boundary, OIDC — unchanged

No pin is introduced, removed, or bumped. Single sources stay: tool images
in `ci/tool-images.env` (tag plus sha256, guard-enforced), tool release
versions in `ci/tool-versions.list`, the Semgrep rules revision in
`ci/semgrep-rules.list`, Node 26 in `.nvmrc`/`engines`, local Python in
`mise.toml`, pytest/ruff in `requirements.txt`. A digest update keeps its
explicit reviewable-change procedure (bump tag, resolve digest, re-run every
fed gate). Local Semgrep and Kingfisher keep running as mise-pinned
binaries at the same digest as CI — untouched here. Provider-specific
files: `.gitlab-ci.yml` and `ci/templates/*.yml` (now purely declarative —
stages, images, needs, dotenv injection, the one `variables:` translation).
Provider-agnostic: everything else under `ci/`. OIDC trust is unchanged by
this change and remains as the archived supply-chain design documents it
(issuer/audience fixed, subject narrowed to this project and the default
branch); keyless signing stays out of scope, registry auth stays the
per-job `CI_REGISTRY_USER`/`CI_REGISTRY_PASSWORD` pair, and no token
exchange is involved.

### D9. Tests: where each test lives
- **Unit (pytest, pure functions — the bulk):** argv computation per gate —
  golden argv asserted against sandbox fixtures (ignore-file entries,
  baseline present/absent/all-zero, blocking on/off, staged, target
  composition `<path>@<digest>`); `resolve_baseline` (empty, all-zero,
  short, full, garbage); the whitespace-encoding rejection. These live as
  unit tests because the computation is a pure function of inputs.
- **Integration (subprocess, the existing sandbox pattern):** wrapper
  consumption — stubbed tools on `PATH` log their argv; exit-code mapping
  (kingfisher 200 with non-blocking and a report → 0; report missing →
  fail; trivy 0/1/other classification; non-empty SARIF requirement); the
  `local.py` flow (prepare → contract merged into env → wrapper called with
  no arguments).
- **No new e2e level:** the pipeline graph itself is exercised by the
  verification step's deliberate bad samples (missing ignore file, unknown
  severity, all-zero baseline, blocking finding), which the repo's archive
  guidance requires anyway.
- Hermetic throughout: stubbed tools, no network, no clock — same rules as
  the existing `test/gates/` suite.

### D10. No pass-through wrappers (operator decision 2026-12-01)

A committed wrapper earns its file only by carrying logic. The ten
`ci/prepare-*.sh` scripts and `ci/check-digests.sh` held none: each was the
same five lines (resolve `ci/` from `$0`, export `PYTHONPATH`, `exec
python3 -m gates.<module>`). The adapter states that call directly —
`PYTHONPATH=ci python3 -m gates.<module>` — because an inline environment
assignment that only makes the gate package importable is not invocation
logic: no tool flags, no thresholds, no command substitution, no computed
assignment. The pipeline-contracts delta amends the adapter scenario
accordingly, and the build-toolchain delta updates the digest guard's
citation. Wrappers with real logic keep their files: every `ci/run-*.sh`
(exit-code mapping, evidence), `ci/semgrep-rules.sh` (a stdout contract
consumed by `run-sast.sh`), the installers, the database prefetches and
`ci/baseline-commit.sh`. The gate modules resolve the repository root from
their own file location, so the module invocation keeps the wrapper's
cwd-independence; only the import path is caller-provided.

## Risks / Trade-offs

- [A wrapper invoked outside the supported paths (no contract) fails with
  the tool's usage error instead of a named message] → accepted by design
  and pinned by a spec scenario; every supported path (CI job chain,
  `local.py`) always provides the contract.
- [The build job itself can pass with a malformed push digest that only
  buildah could produce] → the next preparation fails closed naming
  `IMAGE_DIGEST`; the pipeline never scans or promotes on it.
- [Non-MR pipelines scan more than today] → today they effectively scan an
  empty diff; full scan is the fail-safe direction and the spec delta
  records the behavior change.
- [Contract argv encodes each tool's grammar] → a flag rename during a tool
  upgrade now touches a Python preparation instead of a wrapper — same
  review, single location, and the golden tests pin the argv.
- [Three argv keys per trivy gate repeat most tokens] → explicit data beats
  a clever shared-key grammar the wrapper would have to reassemble.

## Migration Plan

Group order, each landing green: contract helpers (`resolve_baseline`) →
secrets (the reference gate) → sast → the trivy trio (sca, iac,
container-scan) → the buildah duo → sbom/vex → the sign driver strip →
`ci/lib.sh` cleanup → README (contract-rules section) → full verification
with deliberate bad samples. Each gate is an independent revert unit:
restore its wrapper and preparation, drop the `variables:` entry — the job
topology, artifacts, and report paths never move.

## Open Questions

None blocking. Per-gate argv key naming (`IMAGE_VERDICT_ARGS` vs
`TRIVY_IMAGE_VERDICT_ARGS`) settles at implementation; the contract
constraints (single-line values, whitespace rejection, frozen report paths)
hold either way.
