# Design

## Context

See `proposal.md` — Why. The current pipeline already establishes the patterns
this change must follow, and they constrain the approach more than anything else:

- Gate logic lives in provider-agnostic POSIX shell scripts under `ci/`
  (`ci/secrets.sh`, `ci/sast.sh`), tested by ShellSpec under `spec/`, and the
  GitLab adapter under `ci/templates/` only wires jobs to them. A job whose tool
  has its own ENTRYPOINT clears it (as the `secrets` job does) so the script runs
  in the job shell.
- Every tool image is an immutable `tag@sha256` identity in the single file
  `ci/tool-images.env`, re-declared as a `$VAR` in `.gitlab-ci.yml`
  `variables:` and referenced as `$TRIVY_IMAGE` in job modules.
  `ci/check-digests.sh` enforces the pinned file and its required entries, and
  the repository Semgrep rule (`ci/semgrep/pipeline-images.yml`) refuses a bare
  `image:`.
- Inert jobs live in `ci/templates/deferred.yml` with `rules: [{ when: never }]`
  and a TODO naming their future artifact; `build-toolchain` has a scenario
  asserting the deferred tool images are absent from the pinned file.
- Scanner reports are `reports/*.sarif`, gitignored, published with
  `artifacts: { when: always }`.

Trivy's own behaviour that shapes the decisions (verified against the Trivy
documentation, not assumed):

- `trivy fs` / `trivy config` write SARIF with `--format sarif --output <file>`.
- `--exit-code` **does** work with `--format sarif` and with every format: after
  writing its report, Trivy computes the verdict from the filtered results
  (`Results.Failed()`: any vulnerability, any failed misconfiguration, secret or
  licence) and applies `--exit-code` — see `v0.76.2`
  `pkg/commands/artifact/run.go` `Run()` → `operation.Exit()`. It is format
  independent, not table-only.
- What `--exit-code` cannot express is the *severity* threshold in one pass:
  in the same run where SARIF is written it can only gate with either the whole
  severity range or whatever `--severity` filters the report down to. A report
  must still contain MEDIUM/LOW findings that must not block, so the blocking
  decision is separated from the report — see D1.
- The verdict must read the findings themselves, not a severity count: a
  misconfiguration always carries a severity, but a vulnerability may carry
  `UNKNOWN` (CVE without a CVSS score). The blocking test is therefore "any
  finding whose severity is CRITICAL or HIGH", not "no MEDIUM/LOW left".
- Filesystem scanning needs the lockfile (`--scanners vuln` reads
  `pnpm-lock.yaml`); configuration scanning uses `--scanners misconfig` over the
  same path set and uses bundled checks, so it needs no vulnerability database.
- `--ignorefile <path>` replaces the default `.trivyignore` lookup with an
  explicit file; it applies to both scanners.
- `--vex <file>` applies VEX statements during both scans; suppressed findings
  no longer count towards the threshold.
- `--cache-dir` with `--skip-db-update` makes a scan read an already-downloaded
  database from an explicit location and fails when that location holds none.
  `trivy image --download-db-only --cache-dir <dir>` downloads just the database.
- The official image's ENTRYPOINT is `trivy`, so every job in it must clear the
  entrypoint to run shell. The image is based on Alpine (it ships `sh`, `date`,
  `find`, `jq` is **not** assumed — see D2).

Reference pattern for the job shape (from the project's own container scanning
example, adapted): `image: { name: <tag@sha256>, entrypoint: [""] }`,
`TRIVY_CACHE_DIR` as a job variable, `artifacts: { when: always, ... }`,
severity handled by the script rather than by inline flags. The example's
`--format template --template @contrib/gitlab.tpl` (GitLab container-scanning
report) is **not** reused: that report format is for image scans, and this
change needs SARIF for the two scans it owns. `trivy image` is **not** used here;
the IaC gate runs `trivy config`.

## Goals / Non-Goals

**Goals:**

- Two thin provider-agnostic scripts, `ci/sca.sh` and `ci/iac.sh`, that own the
  severity policy and can be tested offline with a stub scanner on `PATH`.
- A prefetchable database: one job downloads it, an 18-hour cache keeps it, SCA
  consumes it through `TRIVY_CACHE_DIR` exactly as the reference pattern does.
- Delete the `iac` and `sca` TODO jobs, promote them to real jobs with no scan
  logic in YAML.

**Non-Goals:**

- No generic "run any Trivy mode" wrapper: the shared code is limited to the
  parts both gates genuinely need — severity policy, ignore file resolution,
  database prerequisite, report publication checks — sourced from `ci/lib.sh`.
  Extracting `ci/trivy.sh` with a mode switch was considered and rejected: it
  would have to parameterise the scanner subcommand (`fs` vs `config`), the
  default scope, the report name and the database prerequisite, which is more
  indirection than two ~30-line scripts.
- No Trivy in hooks (CI-only), no GitLab converting report (`container_scanning`
  / `sast` reports), no per-directory ignore files, no observe-only mode.
- No change to the deferred `container-scan` contract beyond its text.

## Decisions

### D1. Gate scripts parse JSON for the verdict and write SARIF for evidence

`--exit-code` alone cannot implement the policy, not because of the output
format but because of the severity split: the report must keep MEDIUM/LOW while
only CRITICAL/HIGH block, and Trivy gates on *every* failure it reports. Trivy
is invoked three times per gate, each pass doing one thing:

1. `trivy ... --severity "$TRIVY_BLOCKING_SEVERITY" --exit-code 1 --format json
   --output "$tmp"` — the blocking verdict. Exit 0 = nothing blocking; exit 1 =
   a blocking finding; anything else = scan error. The severity filter is
   applied by Trivy itself, so the script never re-implements severity
   comparison (and the `UNKNOWN` edge case is Trivy's to interpret).
2. `trivy ... --format json --output reports/<name>.json` — full evidence with
   every severity (the JSON kept for reading the findings in the log).
3. `trivy ... --format sarif --output reports/<name>.sarif` — the SARIF
   evidence, written in every mode, and a blocking run that left it absent fails
   closed.

Alternatives considered:

- **Single SARIF run + grep for `"level": "error"`** — rejected: the SARIF
  `level` mapping is a Trivy presentation choice for the report format, not a
  documented verdict contract, and it would not exclude suppressed findings
  cleanly.
- **Single run, `--severity`-filtered SARIF** — rejected: the report would lose
  the MEDIUM/LOW findings that must still be visible.
- **One JSON run parsed by `grep`/`jq` for the count** — rejected: `jq` is not
  in the image and a hand-rolled parser is exactly the fragile code Trivy
  already implements. The only hand-written step left is reading exit codes.
- **`--exit-code` with `--format table`** — rejected: no report evidence, which
  is the gate's whole point.

Note that passes 1 and 2 may be collapsed if the blocking verdict can be read
from the full JSON without a parser (it cannot without `jq`); the tasks verify
this and record the final count. If `jq` turns out to be present in the pinned
image, the two JSON passes collapse into one and the script reads the verdict
from `--severity` filtering instead of a second scan.

### D2. Severity policy: shared threshold, blocking for both gates

`TRIVY_BLOCKING_SEVERITY` defaults to `CRITICAL,HIGH` in `ci/lib.sh` and is read
by both scripts, so SCA and IaC block on the same severities by default and
differ only if the pipeline explicitly sets the variable. There is no
`TRIVY_BLOCKING=false`: the project defines both gates as blocking, and the
adoption path for other scanners (the diff baseline) does not exist for
dependency or configuration scans.

### D3. Database prefetch with an 18-hour cache

A `vuln-db` job runs in the first stage, inside the pinned Trivy image with the
entrypoint cleared, and caches `$TRIVY_CACHE_DIR` (`cache: { key: trivy-db, paths:
[.trivycache/], policy: pull-push }`). It downloads only when the cached
database is older than 18 hours or missing, using a `.trivy-db-fetched` stamp
file written beside the database:

```
if stamp younger than 18h  -> reuse, exit 0
else                       -> trivy image --download-db-only --cache-dir ...
                              touch stamp, exit 0
```

The 18-hour window lets a daily pipeline download once while same-day pipelines
reuse. GitLab never expires a `cache:` entry on its own, so the freshness check
lives in the job (and in a small `ci/vuln-db.sh` so the logic is testable
offline), not in cache configuration.

`needs:` does **not** transfer a cache. The SCA job therefore declares the same
`key: trivy-db` cache with `policy: pull`, so it always starts with the
prefetched database and the gate script adds `--cache-dir` + `--skip-db-update`.
The gate still validates that the cache holds a database and fails closed
otherwise: a `needs` dependency on `vuln-db` guarantees ordering, and the cache
guarantees content; either missing means the pipeline fails rather than scanning
without a database.

Alternative considered: job artifact for the database — rejected. The user
specified an 18-hour cache, and a per-pipeline artifact cannot express a cache
window. Alternative: no prefetch, `trivy` downloads on demand — rejected by the
project context (prefetch is explicit) and by the requested cache.

Configuration scan: `trivy config` uses bundled checks and does not need the
vulnerability database, so the IaC job neither declares the cache nor depends
on `vuln-db`.

### D4. Scope

- SCA: `trivy fs --scanners vuln <repo-root>`, which reads `pnpm-lock.yaml` and
  `package.json`. No container scan, no `--scanners secret/license` (secrets are
  Kingfisher's job, licences are out of scope).
- IaC: `trivy config <repo-root>`; the Dockerfile, the
  pipeline files and the migration SQL are in scope. Documentation (`*.md`) is
  excluded, matching the existing Semgrep exclusion rationale (prose produces
  false positives). `trivy config` is the misconfiguration mode itself — the
  pinned 0.76.2 binary rejects `--scanners misconfig` on it (unknown flag) —
  and uses bundled checks, so it needs no vulnerability database. The bundled
  rule set detects Dockerfile, Kubernetes, Terraform, CloudFormation, Helm
  and Ansible formats: the migration SQL stays inside the scan scope but
  produces no findings under it.

### D5. `.trivyignore` is the single exclusion source

A committed `.trivyignore` at the repository root (`#` comments and blank lines
allowed, one entry per line) is passed to both scans with `--ignorefile`, in both
invocations. Unlike the secret scan's `.kingfisherignore`, an empty file is
valid here: it means "nothing ignored". The file must exist and be readable; a
missing file fails both gates closed, so a fresh clone cannot silently scan
unfiltered and a deleted file cannot quietly disable the intended scope.

### D6. VEX input is optional and never generated here

Both scripts accept `VEX_FILE=<path>`; when set and present, `--vex` is passed
and suppressed findings no longer block. When unset, no VEX is used. The signed
VEX supply is the deferred `supply-chain` stage. A configured VEX path that does
not exist fails closed, so a typo cannot disable the justification silently.

### D7. Pinned image and adapter wiring

`TRIVY_IMAGE=aquasec/trivy:0.76.2@sha256:6fa071ef8daa2e58b90cbf1710bedca91adbb3bf98693533226f442035b836a6`
in `ci/tool-images.env`, added to `ci/check-digests.sh`'s required list and to
the ShellSpec valid fixture, declared as `$TRIVY_IMAGE` in `.gitlab-ci.yml`
`variables:`. The `iac` and `sca` jobs move out of `deferred.yml` into the
`check`/`build` modules, each with `image: { name: $TRIVY_IMAGE, entrypoint:
[""] }` and `artifacts: { when: always, paths: [reports/trivy-*.sarif] }`.
`deferred.yml` keeps `docker-build`, `container-scan`, `dast`, `supply-chain`.

### D8. The Trivy binary is pinned by its image tag

Trivy ships inside its image; there is no separate binary install. The image tag
(`0.76.2`) is the version pin and the digest is the integrity pin, consistent
with Semgrep and Kingfisher. A bump is the README's digest refresh procedure.

## Risks / Trade-offs

- [Two scans per gate add runtime] → the lockfile scan takes seconds, every pass
  reuses the database cache, and the verdict pass exits at the first blocking
  finding.
- [`--severity`-filtered verdict could hide a `UNKNOWN`-severity vulnerability]
  → `UNKNOWN` is not in `TRIVY_BLOCKING_SEVERITY` by design, matching the
  project policy (only CRITICAL/HIGH block); it is still in the full report.
- [Trivy gates on all failures when `--exit-code` is used with an unfiltered
  run] → exactly why the verdict pass passes `--severity` and the report passes
  do not use `--exit-code` for the report content; the tasks assert both.
- [`--format sarif` was believed not to gate] → corrected in Context with the
  `v0.76.2` source reference: `Run()` calls `operation.Exit()` for every format.
- [Cache is best-effort in general; here it carries the database] → mitigated by
  the `needs: [vuln-db]` ordering plus the gate's own "cache must hold a
  database" check: a missing cache fails closed instead of passing as clean.
- [`grep`-based JSON counting could mis-count a crafted string value] → the JSON
  is machine-generated by Trivy, only result objects carry `"Severity"`, and any
  parse anomaly (missing `"Results"`) fails closed.
- [Vulnerability database drift makes results vary across the 18-hour window] →
  inherent to SCA; within one run everything reads the same prefetched cache,
  and tests use stub data, never the live database.
- [Config scan false positives on the deliberately hardened Dockerfile or
  pipeline] → `.trivyignore` with a justification per entry; no severity
  downgrade.
- [Artifact/cache size] → the database is tens of MB; cache retention is bounded
  by the 18-hour reuse policy rather than unlimited growth of content.

## Migration Plan

One change, one commit sequence: pinned image + guard, then the shared helpers
and `ci/vuln-db.sh`, then the two gate scripts (tests first), then the jobs, then
the README. Rollback is reverting the change: the two jobs return to
`deferred.yml`, and nothing else depends on them.
