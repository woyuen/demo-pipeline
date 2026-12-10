# Design

## Context

See `proposal.md` — both pipelines are green and measured; this change
removes fat without changing what any gate proves. The gate mechanics stay
exactly as the `pipeline-contracts` spec states them: preparations validate
inputs fail-closed and write dotenv contracts, wrappers execute with no
policy of their own, verdicts ride exit codes. The provider adapter
boundary is unchanged: provider-agnostic logic stays in `ci/gates/` and the
`ci/*.sh` family; the GitLab templates under `ci/templates/` gain two
wiring blocks; the GitHub workflows are untouched here (their restructure
is the follow-up change `github-single-run-adapter`).

## Goals / Non-Goals

**Goals**: one audit site per duplicated fact; no scan pass whose output
nothing consumes; cache reuse where the input is committed; the spec text
stating each contract exactly once, in the present tense; tests green at
every increment through the pinned command surface (`pnpm lint`,
`pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, `pnpm
test:py`).

**Non-Goals**: the GitHub adapter restructure (one run per push, clusters,
composites, act removal — `github-single-run-adapter`); the README
editorial slimming (deferred until that change lands); any gate policy,
blocking severity, threshold, or evidence-format change; product code.

## Decisions

**D1 — The IaC gate drops to two passes, and the spec drift resolves by
removal.** Trivy runs once for the blocking verdict (`--exit-code 1`,
stdout discarded) and once for the published SARIF; the third pass wrote
`reports/trivy-iac.json`, which no adapter publishes and no consumer reads.
The build-toolchain scenario demanding that JSON contradicted both
adapters, so the drift is resolved in the leaner direction: the scenario
names only the SARIF. *Alternative rejected*: publishing the JSON to
honor the existing scenario — it adds a permanent evidence artifact no
consumer will ever read, to keep a scan pass whose removal is the point.

**D2 — The database check rides a contract, not the bytes.** The prefetch
script already verifies the database fail-closed (an update that exits 0
without leaving one fails the job — the measured 2026-12-04 incident).
`ci/grype-db.sh` therefore also writes `reports/grype-db-ok.env`
(`GRYPE_DB_OK=true`, written by the same script, after that verification);
the job publishes it as a transient dotenv artifact. The SCA and matcher
preparations validate that contract through one shared helper in
`contracts.py` and no longer restore or download the database itself —
their execution jobs keep consuming the database unchanged. On GitLab the
preparations' pull-only `grype-db` cache declarations disappear (two full
cache restores saved per pipeline); on GitHub nothing changes in this
change (the run-scoped artifact handoff keeps working), and the follow-up
change rewires the same contract into the rewritten prefetch. The new
artifact identity joins `ci/transient-artifacts.list` as
`- grype-db transient` (GitLab-only in this change; the follow-up change
flips the line to name the GitHub upload). *Alternatives rejected*:
dropping the prepare-side check entirely (loses the early fail-closed
detection that the 2026-12-04 incident motivated); validating the existing
18-hour stamp instead (the stamp lives inside the database transport, so
reading it still costs the full restore/download on GitHub — a contract
artifact is the only cheap carrier).

**D3 — The rule-set cache is keyed on the pin, and the pin is the only
revision mechanism.** The GitLab `sast` job gains a cache entry
(`key: files: [ci/semgrep-rules.list]`, path `.semgrep-cache/`) mirroring
the installer-tarball caches keyed on `ci/tool-versions.list`; the builder
already short-circuits on a complete entry (`.ok` plus `rules.json`), so
an unchanged pin skips the download and the ~4k-rule re-filter. The
`apk add py3-yaml` stays: it is idempotent and the rebuild path needs it.
`SEMGREP_RULES_SHA` becomes mandatory in `ci/semgrep-rules.list`: the
~70-line floating-pin machinery (TTL stamp, metadata fetch, `api_url`) is
unreachable with the committed pin and is deleted with its tests; a
missing or empty sha fails the preparation closed. The rules revision
(311ca4e9ba59d700624539bf658e3d29b134ee77) moves by the explicit review
procedure only: bump the sha in the pin file, which changes the cache key.
*Alternatives rejected*: carrying `rules.json` as an artifact (a new
identity and cleanup concern for a benefit the best-effort cache already
delivers); keeping the floating machinery (never used since the pin
landed; git history preserves it).

**D4 — One owner per duplicated fact.** `RulesConfig.load`
(`ci/gates/semgrep_rules.py`) becomes the single parser/validator of
`ci/semgrep-rules.list`; `sast.py`'s `_require_rules_config` delegates and
maps errors to `ContractError`, which also fixes the SRP wrinkle that the
SAST preparation re-validated a file it does not own. A shared
`require_vex_file` replaces the three identical VEX_FILE checks (sca, vex,
sign). A shared `run_preparation(label, prepare)` in `contracts.py`
replaces the five copied CLI `main()` blocks (each module keeps its
`python3 -m gates.<name>` entry). `local.py`'s six runners and if-chain
become a table once its dead argv forwarding is removed (the four
wrappers it drove accept no arguments). In shell,
`committed_release_asset` in `ci/lib.sh` mirrors `cached_release_asset`
for the committed-digest installers (regctl, cyclonedx-cli) — the
integrity-verification block gets one audit site; `grype-db.sh`'s
duplicated database-presence probe becomes a local function; `iac.py`'s
skip-dirs take `sca.py`'s tuple shape. The supply-chain test trio's
byte-identical sandbox helpers consolidate into `conftest.py` —
identical helpers only, per-tailored helpers stay per file. The deleted
`lib.sh` helpers (`require_cmd`, `require_digest`, `image_for`) have zero
callers: the digest guard is `gates.check_digests` plus the
repository-owned Semgrep rule, and no wrapper resolves image references.

**D5 — `.dockerignore` becomes a whitelist.** `*` plus negations for the
seven entries the Dockerfile copies (`package.json`, `pnpm-lock.yaml`,
`pnpm-workspace.yaml`, `tsconfig.json`, `tsconfig.build.json`, `src/**`,
`migrations/**`) makes the header's "minimal context" true by
construction; the current blacklist misses the real `biome.jsonc` (it
lists `biome.json`) and several root files. Every future root file is
excluded by default — the security-friendly direction. Verification:
`pnpm ci:local docker-build` (the local emulation runs the real build
wrapper) still builds and stages.

**D6 — The prefetch requirement is stated once.** The 18-hour prefetch is
removed from `build-toolchain` (which keeps its distinct
provider-declaration requirement) and lives in `supply-chain-database`,
whose delta carries the consolidated behavior for both consuming gates
plus the D2 contract. Requirements touched by these deltas drop their
historical narration (the "`SKOPEO_IMAGE`-less since…" aside) and state
the contract in the present tense.

**D7 — Dead artifacts are deleted, not archived in place.** `.shellspec`
(a config for a tool no longer pinned, pointing at a `spec/` that no
longer exists; the migration's cleanup search missed it because only the
file *name* carries the tool) and `docs/plans/` (two pre-OpenSpec
planning documents whose executed decisions live in
`openspec/changes/archive/`) leave the tree; git history keeps them. The
seven stale references (`ci/baseline-commit.sh`, `Dockerfile:6`,
`ci/tool-images.env:3`, `README:85`'s nonexistent
`github/codeql-action/upload-sarif`, `.kingfisherignore:1`,
`.trivyignore:1`'s dead scripts and pre-single-scanner "both Trivy gates"
claim, `.semgrepignore`'s never-committed fixtures) are corrected to name
what exists.

**D8 — The hook's SAST scan honors the gate's own prose exclusion.**
Measured on the pinned Semgrep 1.187.0: neither `--exclude` nor
`.semgrepignore` filters an explicitly passed target — exclusions apply
only during target discovery, so the CI scan of `.` excludes markdown
exactly as the argv declares, while the pre-commit hook, which receives
the staged paths from lefthook, scans them — and the first staged prose
carrying the lockfile rule's bare-install form (its generic pattern
permits only the `-g`, `--global`, and package-name variants; the
pinned-pnpm-install wording matched it, observed live on this change's
own captured prose) blocks the commit. The fix lives in the local SAST
entry (`ci/gates/local.py`), the only caller that passes paths: it drops
prose paths before invoking the preparation and, when nothing scannable
remains, exits 0 naming that nothing scannable was staged — the
graceful-degradation precedent of `ci/baseline-commit.sh`, which prints
and exits 0 when no baseline resolves. The preparation and wrapper are
untouched, so the CI path is unchanged.
*Alternatives rejected*: filtering inside `sast.prepare` (the CI entry
passes no paths, so the filter would be hook-only logic inside the
preparation's contract — the local entry is where the hook's inputs are
shaped); a `glob` filter in `lefthook.yml` (the scan scope is gate
policy; moving it into the hook configuration would drift from the CI
argv's declared exclusion); `nosemgrep` annotations on prose (annotating
files the gate already declares out of scope is backwards — the
Dockerfile's annotation covers an intentional in-scope occurrence, not
prose).

## Pinned versions and digests

Nothing new is pinned. The single sources stay `ci/tool-images.env`
(images, tag plus sha256) and `ci/tool-versions.list` (release versions
and committed digests); the Semgrep rules revision stays
`ci/semgrep-rules.list`, whose sha entry becomes mandatory (D3). The
ruleset refresh procedure is unchanged: bump the sha in the pin file —
the cache key changes with it.

## Test split

No new test level appears. Behavioral edits are driven test-first inside
the existing hermetic pytest gate suite (`test/gates/`, stubbed tools and
fetchers, injected clocks): `test_iac.py` loses the JSON argv expectation
first (red), then the pass goes; `test_sca.py` and `test_supply_vex.py`
gain the contract-validation samples (missing contract, malformed
contract, contract-without-database) before the helper lands;
`test_semgrep_rules.py`'s floating-pin tests are replaced by the
mandatory-sha samples first. The residual-shell suite covers
`committed_release_asset` through the same stubbed-wget harness the
installers already use. Adapter wiring changes (the sast cache entry, the
grype-db contract artifact, the classification line) are enforced by the
existing wiring suites — hermetic YAML parses, no network. The
`.dockerignore` change is verified through the local emulation's real
build, not a new unit.

## Risks / Trade-offs

- [The new contract becomes a single point of lying (a published contract
  without a database)] → the contract is written by the same script, in
  the same job, after the same verification that already fails the job;
  the execution job still fails closed on a missing database, so a stale
  or forged contract delays detection, never correctness.
- [A GitLab-only artifact identity complicates the classification grammar
  (`-` in the name column) until the follow-up change] → the wiring
  suites parse the committed file, so the grammar case is enforced from
  the first task; the line flips to a two-provider identity in the
  follow-up change.
- [Removing the floating-pin machinery is a capability removal] → it was
  the user's explicit arbitration; the machinery and its tests remain
  recoverable from git history; the config format documents the sha as
  mandatory from the same task.
- [Whitelist `.dockerignore` could exclude a file a future Dockerfile
  step needs] → the build fails immediately and visibly on the first
  such change (the COPY names the path); the whitelist is the reviewed
  list of what the build consumes.

## Migration Plan

Each task is an independently revertable commit on the pinned command
surface; no data or state migrates. The GitLab pipeline observes the new
contract artifact and the sast cache on its next run; GitHub observes
nothing until the follow-up change. Rollback is `git revert` of the task
commit — the artifact classification and wiring tests move with each
revert.

## Open Questions

None — every item above was explicitly arbitrated before capture.
