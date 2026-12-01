# Design

## Context

The gate logic under `ci/` is ~1,800 lines of POSIX shell (16 scripts plus
`lib.sh`), tested by 12 ShellSpec specs through `pnpm test:shell`. The
pipeline wiring is already a thin adapter: `.gitlab-ci.yml` includes modules
under `ci/templates/` that call the scripts. Two measured facts constrain the
approach (from the archived supply-chain design, 2026-11-28):

- The official Syft, Grype and Cosign images carry no shell a GitLab job can
  run (Syft keeps busybox at `/busybox/sh`, where the runner probe never
  looks; Grype and Cosign are `distroless/static`). Those tools must run on a
  shell-ful pinned base with checksum-verified release installs.
- The Node CI image (`node:26.13.1-bookworm-slim@sha256:...`) ships no
  `python3` — Python needs its own pinned image.

The build job already hands its digest downstream as a dotenv artifact
(`reports/image.env` consumed through `needs:`), so the contract pattern
generalizes something the pipeline already does.

## Goals / Non-Goals

**Goals:**
- Gate logic (validation, parsing, verdicts) in stdlib-only Python, tested
  under pytest; shell reduced to trivial, shared invocations.
- One execution path per tool, byte-identical on any provider adapter.
- Contracts are data: single-line dotenv, never executed, never secret.
- DAST removed cleanly, no deferred stage left.

**Non-Goals:**
- Building a second provider adapter (GitHub Actions): the boundary stays
  provider-agnostic, but only GitLab is wired.
- Any change to security scanners, their versions, or the artifacts they
  produce; no keyless/OIDC signing change; no application or API change.
- Rewriting what is already trivial shell: `install-*.sh`,
  `vuln-db.sh`, `grype-db.sh`, `baseline-commit.sh` stay shell (D5).

## Decisions

### D1. Job topology: prepare → execute, verdicts chained

```
PYTHON_IMAGE (slim, pinned) — the brain
  prepare_<gate>: validate inputs (fail closed, naming what is missing),
                  write the contract dotenv artifact
  audit at consumers: each downstream prepare validates the artifacts it
                  consumes; prepare_promote audits the full evidence set
Tool execution
  shell-ful tools (trivy, semgrep, kingfisher, buildah):
                  own pinned image, script = [ci/run-<gate>.sh]
  shell-less tools (syft, grype, cosign):
                  ALPINE_IMAGE + install-<tool>.sh, then the same wrapper
```

Blocking verdicts are carried by tool exit codes (the execute job fails
directly). Evidence verdicts chain: the spec already obliges `vex` to validate
the SBOM document it consumes and `promote` to compare digests, so consumer-
side validation is not an option there — it is the rule. Standalone validate
jobs would duplicate those checks ("which one is authoritative?"), add jobs
to the critical path (~30-60 s each), and buy only one hop of failure
attribution; fail-closed messages already name the missing artifact by
project convention. The promotion preparation performs the terminal evidence
audit (every expected report exists and is non-empty) because it is the one
consumer that needs the complete set.

*Rejected:* one-job Python gates orchestrating tools via subprocess (needs
Python and the tool co-located, breaking the per-tool image pinning); a
uniform prepare/execute/validate triple per gate (redundant with the chained
validation the specs mandate, more YAML, longer critical path).

### D2. Contract transport: GitLab-native dotenv

`artifacts: reports: dotenv` plus `needs:` injection. The contract file is
plain `KEY=VALUE`, single-line values, no secrets. The file — not the
injection — is the portability unit: a second provider exports the same file
in its adapter (~3 lines of wiring), while every `ci/` file stays
byte-identical. The file is parsed as data, never `source`d: a tampered
contract yields wrong argv, not code execution. Every consumer references
contract values as quoted variables (`"$VAR"`), so no word-splitting or
globbing can reinterpret them; contract values are authoritative at
consumption, and the protected default branch (where pipeline variables are
not user-overridable) is the threat-model boundary.

*Rejected:* sourcing the env file (executes as shell code — safe only by
discipline, not by construction); tool one-liners inline in the YAML
(invocation code would live in the provider layer, so switching provider
rewrites every gate — violating "no change to the scanning steps themselves").

### D3. PYTHON_IMAGE: `python:3.13-slim`, digest-pinned

Recorded in `ci/tool-images.env` (single source of image identity) and
exposed as a root variable, exactly like the other images; `check-digests.sh`
and the Semgrep `pipeline-images` rule enforce the pin. The image hosts only
prepare/audit jobs — no binary is installed into it. Local counterpart: mise
pins CPython 3.13 in `mise.toml`, and a gitignored project `.venv` holds the
dev tooling (`requirements.txt`: pytest, ruff, exact pins). Trivy SCA scans
`requirements.txt` like any other dependency manifest.

*Rejected:* `python:3.13-alpine` (user decision: slim); running gates on the
Node image (measured: no `python3`); `apk add python3` (unpinned, needs
network at job start).

### D4. Execution wrappers: `ci/run-<gate>.sh`

Two-to-four-line wrappers under `ci/`: install-if-needed (shell-less tools),
then `exec tool ...` with every value coming from the contract's injected
variables, always quoted. Flags are either composed in the wrapper from the
contract or leaned onto the tool's native environment variables — both shapes
are 2-4 lines; the choice is made per tool at implementation and does not
affect the specs. The provider YAML carries only `script: [ci/run-<gate>.sh]`,
identical on any provider.

Shell-less tools run the same way everywhere: `ALPINE_IMAGE` + installer +
wrapper. A GHA adapter *could* run them in their official images (its runner
model differs), but that would make the execute layer provider-specific;
uniformity wins.

### D5. What stays shell, and why

- `install-*.sh`: busybox `wget`/`sha256sum`/`tar` on the pinned alpine; the
  base has no Python. Line-for-line the scripts are already readable; the
  only real Python win there is deduplicating three near-copies, which is not
  worth coupling the supply-chain base image to Python (user decision
  2026-11-28: keep `ALPINE_IMAGE` as the base of the supply-chain jobs).
- `vuln-db.sh`, `grype-db.sh`: must run where their tool runs
  (`TRIVY_IMAGE`, `ALPINE_IMAGE`), where no Python exists; 47 and 52 lines,
  linear.
- `baseline-commit.sh`: git plumbing in hook context.
- The sign driver: see D6.
- Residual shell is tested from pytest via `subprocess` with stubbed `wget`
  and stubbed tools on `PATH` (hermetic; covers installers and driver).

### D6. `sign` stays one job, driven by a slim shell driver

The ephemeral private key must never cross a job boundary (artifact, log, or
workspace), so key generation, the three attestations, the signature, and the
offline verification run in a single `ALPINE_IMAGE` job. `prepare_sign`
(Python) validates every document and computes every argument; the driver is
reduced to a `cosign` command sequence plus key hygiene (`trap rm`), with no
validation logic of its own.

### D7. Python code: stdlib only, one layout

- `ci/gates/` package: `contracts.py` (dotenv writer/validator, image
  reference validation — the successor of `lib.sh`'s helpers), per-gate
  modules (prepare/audit logic), `local.py` (the local entry chaining
  prepare → tool → audit in one invocation, used by the hooks).
- Gate code uses the standard library only (`json`, `argparse`, `subprocess`,
  `hashlib`, `pathlib`). Dev tooling: pytest and ruff, pinned. Ruff goes
  beyond the "pytest only" discussed earlier; leaving ~1,500 lines of gate
  Python unlinted contradicts the project's own gate discipline, and the
  cost is one dev-only pinned dependency, scanned like the rest.
  *Rejected:* no Python linting at all.
- `pnpm test:py` (pytest) and `pnpm lint:py` (ruff) call the committed
  wrappers `ci/test-py.sh` and `ci/lint-py.sh`, which bootstrap the project
  virtualenv from `requirements.txt` through `ci/py-tool.sh` and run
  identically locally, in the hooks (lefthook chains `pnpm lint:py` as its
  own parallel command), and in CI. `pnpm lint` stays Biome-only: the CI lint
  job is a Node job that runs `pnpm lint`, and no pinned image carries both
  pnpm and Python, so ruff cannot join it there; the CI gate-logic job
  (`PYTHON_IMAGE`) runs the two wrappers directly. (Amended during apply,
  2026-11-29: measured — the Node image ships no `python3`, `PYTHON_IMAGE`
  ships no node/pnpm, and ruff has no official npm distribution.) The vitest
  suite is untouched.

### D8. Tests: pytest replaces ShellSpec

- Unit (many): contract writers/validators, verdict classifiers, document
  checks — pure functions, ported from the ShellSpec specs that currently
  define the gates' behavior.
- Integration (fewer): prepare → contract → wrapper flows through `subprocess`
  with stubbed tools and a stubbed `wget` on `PATH`; deliberately corrupted
  checksums must fail the installer under test (bad-sample verification).
- Hermeticity: no network, injected clocks, no shared mutable state — same
  rules as the API suite. Tests live in `test/gates/` (outside the vitest
  glob). ShellSpec (`spec/`, `pnpm test:shell`, the mise pin) is retired only
  after every gate has its pytest replacement.

### D9. DAST removal

Delete `ci/templates/deferred.yml` and its include; the spec requirement is
removed by the delta. Cleanup: DAST/ZAP lines in `openspec/config.yaml`
(context) and the README; the `service-health` Purpose still names the DAST
readiness wait — per the OpenSpec tooling, a purpose edit goes directly into
`openspec/specs/service-health/spec.md` (a task, not a delta). The
`service-health` requirements are untouched: the health check remains the
build smoke test.

### D10. Pins, refresh, and the adapter boundary

- Pins and their single source: tool images (incl. the new `PYTHON_IMAGE`)
  in `ci/tool-images.env`; Syft/Grype/Cosign release versions in
  `ci/tool-versions.list`; Semgrep rules revision in the rules
  configuration; Node 26 in `.nvmrc`/`engines`; local Python in `mise.toml`;
  pytest/ruff in `requirements.txt`. Every image reference is
  `tag@sha256:<64 hex>`; a bare tag fails the digest guard and the Semgrep
  rule. Refresh follows the existing README procedure (bump tag, resolve
  digest, re-run every gate it feeds); a new `PYTHON_IMAGE` entry follows the
  same reviewable-change rule.
- Local Semgrep and Kingfisher keep running as mise-pinned binaries at
  version parity with the CI images, exactly as the archived designs set.
- Provider-specific files: `.gitlab-ci.yml`, `ci/templates/*.yml` (job graph,
  image variables, dotenv injection, artifact declarations). Provider-
  agnostic files: everything else under `ci/`, plus `requirements.txt`.
- OIDC trust flow: unchanged by this change (keyless signing stays out of
  scope; registry auth stays the per-job `CI_REGISTRY_USER` /
  `CI_REGISTRY_PASSWORD` pair; no token exchange is involved).

## Risks / Trade-offs

- [Two languages under `ci/`] → shell is reduced to installers, wrappers,
  and the sign driver; every residual script is exercised from pytest, so
  there is one test stack and one place to look for coverage.
- [Failure attribution is one hop: an upstream evidence failure surfaces in
  the downstream prepare's job name] → fail-closed messages name the missing
  artifact (project convention), and blocking verdicts still fail at the
  exact execute job that produced them.
- [Critical path lengthens by ~1-2 minutes (about four small prepare jobs on
  the supply-chain tail)] → accepted; parallel gates pay nothing.
- [dotenv report limits (variable count, single-line values)] → contracts
  are a handful of single-line configuration values by construction.
- [Local/CI interpreter drift] → both pinned to the same 3.13 minor (mise
  locally, `PYTHON_IMAGE` in CI).
- [ruff is a new dev dependency] → dev-only, exact-pinned, SCA-scanned with
  the rest of `requirements.txt`.

## Migration Plan

1. **DAST removal** — delete the deferred job and its include, clean the
   context/README mentions; pipeline stays green throughout.
2. **Python bootstrap** — `PYTHON_IMAGE` pin + guard entry, mise Python pin,
   `.venv` + `requirements.txt`, `pnpm test:py`, ruff chained into
   `pnpm lint`, gate-logic test job in CI.
3. **Contract library** — `contracts.py` TDD (dotenv writer, image reference
   validation), hermetic unit tests.
4. **Gate by gate**, each as port-tests-red → implement → wire → verify
   (green on the clean sample, failing on a deliberately bad sample):
   `check-digests` → `sast` → `secrets` → `sca` → `iac` → `container-scan`
   → `docker-build` (plus its record-digest post step) → supply-chain
   `sbom` and `vex` (prepare + execute) → `sign` (prepare + driver) →
   `docker-promote` (prepare audit + execute).
5. **Retire ShellSpec** — remove `spec/`, `pnpm test:shell`, the mise pin.
6. **Rules and docs** — rewrite AGENTS.md and `openspec/config.yaml` rules
   (shell → Python + contracts), finish the README and the
   `service-health` purpose edit.

Rollback: each gate migration is an independent step; reverting it restores
the previous `.sh` gate and removes that gate's prepare job and `needs:`
edge. The contract jobs are additive and no published artifact depends on
them.

## Open Questions

None blocking. Per-wrapper flag composition (wrapper composes flags vs
native tool environment variables) is settled at implementation; both shapes
fit D4 and change neither the specs nor the task breakdown.
