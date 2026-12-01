# Proposal

## Why

The pipeline's logic — input validation, report parsing, verdict
classification, cross-gate reconciliation — lives in ~1,800 lines of POSIX
shell under `ci/`, a language where JSON handling and argument validation are
verbose, error-prone, and only testable through ShellSpec. The heaviest gate
(`ci/supply-chain.sh`, 474 lines) validates digests with `case`/`grep`,
inspects SBOM/VEX documents in shell idioms, and cross-checks two scanners'
reports by string surgery. Migrating the gate logic to a stdlib-only Python
package makes it readable, testable under pytest, and reusable, while shell
survives only as thin, uniform tool invocations. At the same time the only
remaining deferred stage, DAST, is judged not worth its place in a demo
pipeline and is dropped permanently.

## What Changes

- **DAST is permanently out of scope.** The deferred `dast` job declaration
  and its include are removed, and the "Deferred stages are inert" requirement
  is removed: no deferred stages remain. DAST mentions are cleaned from the
  project context and the README.
- **Gates become contract-driven.** Each gate gains a Python preparation step
  that validates its inputs (failing closed, naming what is missing) and
  writes a dotenv contract; the tool executes through a committed one-line
  wrapper under `ci/`; blocking verdicts are carried by the tool's exit code;
  evidence verdicts chain through the consuming preparation; the promotion
  preparation audits the complete evidence set before publishing.
- **A new pinned image hosts the Python jobs.** `PYTHON_IMAGE`
  (`python:3.13-slim`, tag plus sha256 in `ci/tool-images.env`) runs
  preparation and audit jobs. Local development gets the same Python through
  mise and a project virtualenv.
- **Gate logic migrates to Python** (stdlib only): SAST, secrets, SCA, IaC,
  container scan, the supply-chain modes, the digest guard, the Semgrep rules
  fetcher, and the build/promotion logic. `ci/lib.sh` becomes a Python module.
- **Shell survives only as execution**: the checksum-verified installers
  (`install-*.sh`) on the pinned alpine base, one-line `run-*.sh` execution
  wrappers, the slimmed single-job sign driver, and the small prefetch and
  baseline scripts.
- **The three shell-less tools (Syft, Grype, Cosign) run uniformly** on the
  pinned alpine base through installer plus wrapper, on every provider; their
  official images (measured to carry no shell a GitLab job can run) are never
  used. Provider YAML stays pure wiring: the same `ci/` files are called
  byte-for-byte on any provider.
- **pytest replaces ShellSpec** as the single test stack, including subprocess
  tests of the residual shell; `pnpm test:py` replaces `pnpm test:shell`.
  Python gate code is linted by ruff alongside Biome for TypeScript.
- **Rules are rewritten** in AGENTS.md and `openspec/config.yaml`: from
  "provider-agnostic POSIX shell scripts under `ci/`" to "Python gate logic
  plus thin shared wrappers; provider YAML only wires them together".
- No public API route changes (**no BREAKING**); application code,
  dependencies, and the product contract are untouched. No new security
  scanner is introduced — the existing tools keep producing exactly the
  artifacts they produce today.

## Capabilities

### New Capabilities

- `pipeline-contracts`: contract-driven gate execution — preparation validates
  inputs and writes the dotenv contract, contracts are data (single-line
  `KEY=VALUE`, no secrets, immutable image references), tools execute through
  shared one-line wrappers, shell-less tools run uniformly on the pinned
  alpine base, verdicts chain through consumers, the promotion preparation
  audits the evidence set, gate tests are hermetic under pytest, and the same
  gate steps run locally through one Python entry.

### Modified Capabilities

- `build-toolchain`: DAST leaves the stage enumeration and the deferred-stage
  requirement is removed; the pipeline gains contract-preparation jobs and a
  Python gate-test job; `PYTHON_IMAGE` joins the pinned images; the hook gates
  call the Python local entry instead of the shell scripts.
- `service-health`: the purpose text drops its DAST readiness mention; its
  requirements are unchanged.

## Impact

- `ci/`: `supply-chain.sh`, `lib.sh`, `sast.sh`, `secrets.sh`, `sca.sh`,
  `iac.sh`, `container-scan.sh`, `docker-build.sh`, `docker-promote.sh`,
  `check-digests.sh`, `semgrep-rules.sh` are replaced by Python modules and
  wrappers; `install-*.sh`, `vuln-db.sh`, `grype-db.sh`, `baseline-commit.sh`
  remain shell.
- `.gitlab-ci.yml` and `ci/templates/`: jobs rewired (preparation jobs, dotenv
  artifact reports, wrapper calls, Python test job); `ci/templates/deferred.yml`
  removed.
- `spec/` (ShellSpec) is removed; a pytest suite replaces it.
- `mise.toml` (Python pin), `requirements.txt` (new), `package.json`
  (`test:py`), `.gitignore` (virtualenv).
- AGENTS.md, `openspec/config.yaml`, and README.md updated for the new rules
  and the DAST removal.
- `supply-chain-provenance` needs no delta: its observable contract (documents
  produced, fail-closed outcomes, attestation linkage) is preserved by the
  migration.

## Out of Scope

- DAST (OWASP ZAP) — permanently, not deferred.
- Cosign keyless signing via GitLab OIDC (the in-step ephemeral key pair
  stays).
- Building a second provider adapter (GitHub Actions): the architecture keeps
  the boundary provider-agnostic, but only the GitLab adapter is wired.
- Any product/API change (refresh tokens, rate limiting, new routes) —
  already excluded by the project context.
