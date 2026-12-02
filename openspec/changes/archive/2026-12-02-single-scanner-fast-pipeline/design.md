# Design

## Context

The pipeline today runs two vulnerability scanners and two misconfiguration /
dependency scanners over overlapping content, with two prefetched databases and
stage barriers that serialize independent work (~8 minutes end to end). The
supply-chain change of 2026-11-28 deliberately built a two-scanner divergence
gate (its D10); the user retired that design on 2026-12-02 in favour of one
scanner, one database, a dedicated IaC scanner, and dependency-driven
scheduling. See `proposal.md` for the motivation; the specs carry the resulting
behavior. This document covers only the how.

Current wiring referenced below: `ci/gates/{sca,iac,container_scan,supply_chain,docker_promote}.py`
(preparations), `ci/run-{sca,iac,container-scan,vex}.sh` (execution wrappers),
`ci/vuln-db.sh` (trivy-db prefetch), `ci/templates/*.yml` (provider adapter
modules), `ci/tool-images.env` (image identity), `ci/tool-versions.list`
(release pins).

## Goals / Non-Goals

Goals: one vulnerability scanner (Grype) covering dependencies and image; one
vulnerability database (grype-db) prefetched once; the IaC gate stays on Trivy
(unchanged scope, severity policy and exclusion file); a needs-driven schedule
with the image build at pipeline start; the evidence chain (Syft SBOM → Grype
match → Cosign sign) otherwise untouched.

Non-Goals (design-level): no local execution of Grype/Checkov — they need a
database download or an image pull, so they stay CI-only heavy gates like Syft
and Cosign (the hooks' surface is unchanged: lint, typecheck, test, Kingfisher,
Semgrep through `ci/gates/local.py`, whose pinned images stay identical to CI
through `ci/tool-images.env`); no divergence/second-opinion mechanism; no
merging of the three supply-chain job pairs; no change to the registry flow,
the OIDC decision, or the signing path.

## Decisions

### D1. Grype is the single vulnerability scanner (user decision 2026-12-02)

Two Grype invocations replace three Trivy passes plus one Grype pass:

```
SCA gate      grype dir:<repo>          --fail-on high --vex vex/openvex.json
              catalogue: syft source scan of the clean checkout
              (pnpm-lock.yaml, package.json, requirements.txt)

Image gate    grype sbom:reports/sbom.syft.json   (the supply-chain matcher pass,
                                             promoted from evidence to verdict)
              same --fail-on, same committed VEX input
```

Rejected alternatives: keeping the Trivy image scan as a second opinion (the
redundancy the user rejected — three overlapping vuln passes over the same
content); introducing a different second scanner such as OSV-Scanner (still two
scanners, two databases, two verdict policies to reconcile); keeping Trivy for
SCA only (keeps `trivy-db`, `TRIVY_IMAGE`, and the second scanner — contradicts
both stated goals). The 2026-11-28 D10 rejection of `--fail-on` for the matcher
applied to a *second* matcher whose VEX identifiers were authored against the
first; with one matcher the verdict and the VEX input are the same tool's, so
the objection dissolves.

### D2. The SCA pass scans the repository source in the clean checkout

The sca job does not extend `.node`, so its workspace holds only the checkout:
no `node_modules`, no caches. Grype's source scan catalogues the committed
dependency graph (syft catalogues `pnpm-lock.yaml`, `package.json`, and
`requirements.txt` — the Python dev tooling gets scanned, as it was under
Trivy). The skip directories stay as they are today (`.git`, generated output,
caches). One invocation produces the verdict and the evidence:

- verdict: `--fail-on high` (CRITICAL and HIGH), the committed VEX applied — a
  statement-suppressed finding is not a match and cannot block;
- evidence: `-o json` → `reports/grype-sca.json`, `-o sarif` →
  `reports/grype-sca.sarif` (full severity, published even on failure).

Fallback if measurement (task 1.x) shows Grype skips output writing on the
blocking exit: split into a verdict pass and an evidence pass, mirroring the
wrapper pattern Trivy used. Measured facts to verify on the pinned Grype
0.122.1: outputs are written before the non-zero exit; VEX-suppressed findings
land outside the blocking set.

The shared blocking severities stay one computed value in the preparations;
the environment variable is renamed from `TRIVY_BLOCKING_SEVERITY` to
`SCAN_BLOCKING_SEVERITY` and feeds the SCA preparation, the IaC preparation,
and the supply-chain matcher preparation — one threshold, three gates, no
per-gate default anywhere else.

### D3. The image verdict moves into the supply-chain matcher pass

`prepare_vex` (in `ci/gates/supply_chain.py`) gains the blocking-severity
validation and the verdict argv; `run-vex.sh` gains the exit-code split the
container-scan wrapper had: 0 clean, 1 blocking finding (exit non-zero with the
report paths), anything else a scan error that blocks in every mode. The
matcher consumes the SBOM catalogue of the staged digest — never the registry
— so the registry-authenticated scan passes disappear entirely; the catalogue
pass (Syft) keeps authenticating through its documented environment variables.
`prepare_sign` drops the divergence cross-check and the `TRIVY_SARIF`
requirement; the promotion audit (`docker_promote.py`) drops
`reports/trivy-image.sarif` and gains `reports/grype-sca.sarif` +
`reports/checkov-iac.sarif`. The committed VEX statements are unchanged: both
name CVE identifiers and package PURLs the matcher reports, and the task list
re-verifies them against the new gate instead of re-authoring them.

### D4. The IaC gate stays on Trivy (user decision 2026-12-02, after measurement)

The plan was to replace the IaC gate with Checkov in the official
`bridgecrew/checkov` image. The measurement on the then-current pinned image
(`bridgecrew/checkov:3.4.14@sha256:3f1d4443…`) rejected it:

- every dockerfile check reports `severity: null` — verified in the JSON
  output and in the check classes' sources; no dockerfile check defines a
  severity, and the severity levels come from the Prisma Cloud platform, not
  the open-source tool (independently confirmed by a published checkov guide,
  which measured `--hard-fail-on HIGH` having no effect without an API key);
- consequently `--hard-fail-on CRITICAL` / `HIGH,CRITICAL` never blocks a
  dockerfile finding (measured: a failed scan exits 0), so the specified
  CRITICAL/HIGH blocking policy is unimplementable there;
- the only working checkov blocking modes are "any failed check blocks"
  (checkov's native exit 1) or explicit check-id lists — a different, stricter
  policy than the spec, and a list of rules the gate would have to maintain,
  contradicting "the gate carries no exclusion list of its own";
- checkov's fail-open edges (a missing `-f` file exits 0; a framework/file
  mismatch exits 0 with no output) would all fall on the preparation and
  wrapper to neutralize.

Keeping Trivy preserves the specified severity policy (Trivy carries real
severities for its configuration checks), the unchanged scan scope, the
committed `.trivyignore` with its justified entries, and the existing
three-pass wrapper — no gate rewrite. The IaC gate keeps `TRIVY_IMAGE` pinned;
no `CHECKOV_IMAGE` is added. Two small preparation changes (task 2.1): the
shared threshold variable becomes `SCAN_BLOCKING_SEVERITY` (D2), and the dead
VEX input is dropped — a configuration scan adjudicates no vulnerabilities, so
`--vex` had no effect there and VEX stays with the Grype gates.

### D5. The trivy-db prefetch job disappears; grype-db serves both Grype gates

`vuln-db` (trivy-db) is deleted with its wrapper, template module, cache, and
tests. The existing `grype-db` prefetch (stamp-beside-the-database, 18-hour
window, pull-only at the consumers) becomes the single database source: the
sca preparation validates the cache holds a database (as it did for trivy-db)
and the matcher preparation keeps doing the same. A gate never downloads a
database itself; a missing database fails closed at the preparation.

### D6. Dependency-driven scheduling: stages group, needs schedule

Every job declares explicit `needs:`; no job anywhere waits on its stage
barrier. The image chain starts at pipeline start (`docker-build-prepare` with
`needs: []`), so `docker-build` overlaps lint, tests, SAST, SCA, and IaC. The
cheap fail-fast gates (lint, check-digests, secrets, gate-logic, iac) still all
start at t=0 and report first; `interruptible: true` stays the default so a
superseded push cancels the tail. The stage list survives as grouping (GitLab
requires it and the UI uses it): check, build, package, secure — with the same
job-to-stage assignments as today minus the deleted jobs, and every
cross-stage ordering expressed as `needs:` (which GitLab restricts to
earlier-or-same-stage jobs; the assignment satisfies that).

Rejected alternatives: making the heavy jobs `need` the cheap gates first
(re-serializes the pipeline and re-creates the barrier the change removes);
merging the supply-chain job pairs (the prepare→execute alternation is forced
by image boundaries — Python preparation jobs and alpine tool jobs cannot
share a workspace — and the chain is ~2 minutes of real tool work); collapsing
to fewer stages (pure cosmetics, changes nothing measurable).

Accepted cost (overridden by user decision 2026-12-02): when an unrelated
cheap gate fails, heavy jobs already running complete anyway. GitLab does not
cancel siblings on failure — but the adapter now sets
`workflow: auto_cancel: on_job_failure: all`, which cancels the pipeline and
every running job as soon as one job fails, so the waste is one job at most
and usually none. The promotion audit keeps its complete `needs:` set (minus
container scan) so nothing publishes on partial evidence.

Expected wall-clock: critical path becomes
`max(node setup + tests, docker-build) → sbom → vex → sign → promote-audit →
promote`, with every other gate inside the parallel envelope. Target roughly
half of the current ~8 minutes; measured on the first GitLab run and recorded
in the README (a task, not an assumption).

### D7. Test strategy: hermetic gate tests, deliberate bad samples, one trial run

No product code changes, so `pnpm test` (vitest, supertest in-process) is
untouched. All new logic is Python gate code: hermetic pytest under
`test/gates/` following the existing pattern — stub `grype` commands on `PATH`
with controllable exit codes and log capture, inject the clock, real contract
files in temporary directories. Per gate, the tests cover: every fail-closed
input (missing VEX input, missing database cache, missing `.trivyignore`,
malformed severity variable); the computed argv in the contract (exact flags,
thresholds, targets); the wrapper's verdict mapping (stub exit 0 → clean,
2 → blocking, other → scan error); evidence publication on failure. Why this
level: the gates are pure input→contract functions and one-line wrappers —
unit tests with stubs cover them fully; the tools themselves are measured
once, below. `test_container_scan.py` is deleted with its module; the vuln-db
cases leave `test_residual_shell.py` (the grype-db cases stay); `test_iac.py`
keeps its wrapper coverage (the Trivy wrapper is unchanged) and drops the VEX
input cases.

Every security-gate task also verifies the gate fails on a deliberately bad
sample, not only that it passes clean: a stubbed HIGH match blocks the SCA
gate and the matcher pass; a stubbed HIGH check blocks the IaC gate; a VEX
statement suppresses the HIGH match and passes. Finally one live trial run on
GitLab proves the real tools agree with the stubs (README keeps the trial
commands), and records the wall-clock before/after.

### D8. Pins and refresh

Unchanged mechanisms, adjusted contents: `ci/tool-images.env` is unchanged —
`TRIVY_IMAGE` stays (the IaC gate's identity) and no `CHECKOV_IMAGE` is added;
the root `variables:` block mirrors that. `ci/tool-versions.list` is untouched
(Grype 0.122.1, Syft 1.57.2, Cosign 2.6.5 were already pinned there — a Grype
bump now feeds both the SCA gate and the matcher, so the refresh procedure
re-runs both plus the IaC gate). The Dockerfile bases and the Node pin
(26.13.1) are untouched. A `TRIVY_IMAGE` digest bump re-runs the IaC gate only
(the existing README procedure).

### D9. OIDC, registry flow, and signing are untouched

The platform's registry token endpoint authenticates HTTP Basic credentials
only, so the OIDC id_token exchange for registry credentials stays unsupported
and Cosign keyless stays out of scope: signing keeps the per-job ephemeral key
pair, generated and verified inside the sign job. The stage → scan → promote
registry flow is unchanged (staging tag handoff, digest record, promotion
verification), with "scan" now meaning the catalogue + matcher pass.

### D10. The provider adapter boundary is preserved

Provider-specific files remain exactly `.gitlab-ci.yml` and
`ci/templates/*.yml`; everything under `ci/gates/` and every `run-*.sh` stays
provider-agnostic. The rewiring adds no thresholds, exit-code maps, or tool
flags to the YAML — the new gate argv are computed in `gates/sca.py`,
`gates/iac.py`, and the matcher mode of `gates/supply_chain.py`, exactly as
before. Wiring a second provider remains a new adapter file only.

## Risks / Trade-offs

- [One catalogue for the image] If syft misses a package in the image, both
  the SBOM and the image verdict miss it silently — there is no second
  catalogue anymore. → Mitigation: syft is the cataloguer the SBOM already
  trusts for publication; the SCA pass independently catalogues the app's
  language deps from the source, so application dependencies get a second,
  source-side look. The residual single-catalogue surface is the base image's
  OS packages.
- [One database for both gates] A stale or broken grype-db now fails both
  vulnerability gates at once. → Fail-closed at the preparations either way; a
  gate never downloads its own database or passes as clean on a missing one.
- [Parallel waste on failing pushes] Heavy jobs keep running after an
  unrelated cheap gate fails. → Superseded by the user decision of
  2026-12-02: `workflow: auto_cancel: on_job_failure: all` cancels every
  running job as soon as one fails, so the waste is at most the one failing
  job's tail.

## Migration Plan

One change, one pipeline: the matcher verdict, the re-tooled SCA gate, the
container-scan removal, and the needs rewiring land together — there is no
window in which the image has no blocking verdict. No data or registry
migration: the VEX statements are unchanged, the staged/published tags follow
the same flow. Rollback: revert the commit; the previous pipeline definition,
gates, and image pin return from history (`openspec` main specs would need the
change un-archived — the revert restores the code, the spec delta stays
archived). After landing, update the stale Trivy mentions — the sentences that
still describe Trivy as the SCA/image scanner — in `AGENTS.md`, the README,
and the `openspec/config.yaml` context block (Trivy stays the IaC scanner, so
its IaC mentions and the `shell:trivy` permission line stay).
