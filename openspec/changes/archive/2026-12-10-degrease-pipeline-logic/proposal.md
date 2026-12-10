# Proposal

## Why

Both provider pipelines are green and measured, which makes this exactly the
moment to pay down the accumulated fat: a full Trivy scan pass whose output
nothing consumes, a rule-set rebuild on every pipeline run, tens-of-megabytes
database transfers that exist only for an emptiness check, dead shell
helpers, and validation logic duplicated two to five times across the gate
modules. None of it changes what the gates prove; all of it costs runtime,
review effort, or both.

## What Changes

- **Remove the dead IaC JSON pass.** `ci/run-iac.sh` runs Trivy three times;
  the second pass writes `reports/trivy-iac.json`, which no adapter
  publishes, no consumer reads, and the promotion's evidence audit never
  checks. The pass is removed (two passes remain: the blocking verdict and
  the published SARIF), and the spec scenario that demanded the JSON is
  corrected — today the requirement says the JSON is available as a
  pipeline artifact while neither adapter publishes it, so the contract and
  the code disagree either way and this resolves the drift in the leaner
  direction.
- **Cache the Semgrep rule set.** The rules revision is pinned
  (`ci/semgrep-rules.list`) and the builder already short-circuits on a
  complete cache entry, but no provider persists `.semgrep-cache/`, so every
  pipeline re-downloads the rules tarball and re-parses thousands of rule
  files. The GitLab `sast` job gains a cache entry keyed on the pin file
  (the GitHub side lands with the adapter restructure change, which rewrites
  that job).
- **Fail-closed database check without the bytes.** The Grype prefetch job
  already verifies the database it produced (an empty update fails the job).
  It now also publishes a tiny dotenv contract (`GRYPE_DB_OK`) carrying that
  verified fact; the SCA and matcher preparations validate the contract
  instead of restoring/downloading the whole database just to check it is
  non-empty. The execution jobs keep consuming the database itself. Two
  full-database cache restores per GitLab pipeline disappear.
- **Remove the floating-pin machinery.** `SEMGREP_RULES_SHA` is pinned and
  has never floated; the ~70-line follow-the-default-branch path (TTL stamp,
  metadata fetch) is unreachable and goes away. The pin becomes mandatory in
  the config format.
- **Delete dead code.** Three `ci/lib.sh` helpers with zero callers
  (`require_cmd`, `require_digest`, `image_for` — superseded by
  `gates.check_digests` and the repository-owned Semgrep rule), the argv
  forwarding in `ci/gates/local.py` to wrappers that accept no arguments,
  the leftover `.shellspec` config (the shellspec era ended with the Python
  migration; its cleanup search missed the hidden file because only its name
  carries the tool), and the superseded pre-OpenSpec planning documents
  under `docs/plans/` (their executed decisions live in
  `openspec/changes/archive/`).
- **Fix seven stale references.** `ci/baseline-commit.sh` cites
  `ci/sast.sh`/`ci/secrets.sh`; the Dockerfile and `ci/tool-images.env`
  cite `ci/check-digests.sh`; the README cites
  `github/codeql-action/upload-sarif`, which no workflow uses; and the three
  scope-file headers (`.kingfisherignore`, `.trivyignore`, `.semgrepignore`)
  cite removed scripts, a two-gate Trivy claim that predates the
  single-scanner change, and rule fixtures that were never committed.
- **The hook's SAST scan skips staged prose.** The gate's argv declares
  `--exclude *.md` — prose is out of the scan by declared intent — but
  semgrep applies exclusions only during target discovery, never to
  explicitly passed paths, and the pre-commit hook passes the staged
  files explicitly. Any staged prose carrying the lockfile rule's
  bare-install form (the generic pattern allows only the `-g`/
  `--global` variants) therefore blocks the commit — observed live on
  this change's own captured prose. The local SAST entry now filters
  prose from the staged paths and, when nothing scannable remains, exits
  0 naming it; the scope policy stays in the gate code, not in the hook
  configuration.
- **Factor duplicated logic (behavior unchanged).**
  - One owner parses `ci/semgrep-rules.list`: `RulesConfig.load` in
    `ci/gates/semgrep_rules.py`; the SAST preparation delegates instead of
    re-validating the same file with a copied regex.
  - One `require_vex_file` in `ci/gates/contracts.py` replaces three
    identical VEX_FILE checks (sca, vex, sign); one shared database
    validation replaces the duplicated checks in sca and vex (it now
    validates the prefetch contract).
  - One shared `run_preparation` CLI helper replaces the five copied
    `main()` blocks; `ci/gates/local.py`'s six near-identical runners and
    if-chain become a table.
  - One `committed_release_asset` helper in `ci/lib.sh` mirrors
    `cached_release_asset` for the committed-digest installers
    (`install-regctl.sh`, `install-cyclonedx-cli.sh`), whose
    cache→download→sha256-verify blocks were near byte-identical: integrity
    verification code gets one audit site instead of two.
  - The duplicated database-presence probe in `ci/grype-db.sh` becomes a
    local function; `iac.py`'s skip-dirs tuple is normalized to the same
    shape `sca.py` uses; the identical sandbox helpers of the three
    supply-chain test files consolidate into `test/gates/conftest.py`.
- **Invert `.dockerignore` to a whitelist.** The current blacklist misses
  the actual `biome.jsonc` (it lists `biome.json`) and several root files,
  contradicting its own minimal-context header. A `*` plus the seven
  entries the Dockerfile really copies makes the minimal context true by
  construction and excludes every future root file by default.
- **Consolidate the duplicated prefetch requirement.** The 18-hour Grype
  prefetch is stated as a full requirement in both `build-toolchain` and
  `supply-chain-database`; the dedicated capability keeps the behavior and
  `build-toolchain` keeps only its distinct provider-declaration
  requirement. Requirements touched by these deltas also drop their
  historical narration ("…-less since…") and state the contract in the
  present tense.

No new security tool is introduced. The tools keep producing exactly the
artifacts they produce today — the one removal is a report file nothing
consumed (`reports/trivy-iac.json`, superseded by the published
`reports/trivy-iac.sarif`); the one new artifact identity is the transient
`GRYPE_DB_OK` dotenv contract.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: the IaC evidence scenario drops the never-published JSON
  report; the SAST rules scenario drops the floating-pin refresh window and
  names the cache keyed on the pinned source; the duplicated 18-hour
  prefetch requirement is removed in favor of `supply-chain-database`'s;
  touched requirements lose their historical narration.
- `supply-chain-database`: the prefetch requirement gains the fail-closed
  `GRYPE_DB_OK` contract publication, and the consumer requirement names the
  contract as what the consuming preparations validate.

## Impact

- **Gate logic** (`ci/gates/`): `iac.py`, `sca.py`, `sast.py`,
  `semgrep_rules.py`, `secrets.py`, `supply_chain.py`, `contracts.py`,
  `local.py`.
- **Shell** (`ci/`): `run-iac.sh`, `lib.sh`, `grype-db.sh`,
  `install-regctl.sh`, `install-cyclonedx-cli.sh`, `baseline-commit.sh`.
- **Adapter wiring**: `ci/templates/check.yml` and `ci/templates/build.yml`
  (the sast cache entry), `ci/templates/secure.yml` (the grype-db contract
  artifact), `ci/transient-artifacts.list` (the new transient identity).
- **Root files**: `.dockerignore` (whitelist inversion), stale comments in
  `Dockerfile`, `ci/tool-images.env`, `.kingfisherignore`, `.trivyignore`,
  `.sempegignore`, `ci/baseline-commit.sh`; deletion of `.shellspec` and
  `docs/plans/`; README corrections (the codeql claim, the JSON report, the
  floating pin).
- **Tests** (`test/gates/`): expectations updated test-first for every
  behavioral edit; duplicated validation tests consolidate; no test is
  deleted without its behavior.
- **Out of scope**: the GitHub adapter restructure (one run per push, the
  cluster cut, the composites, the act removal — separate change
  `github-single-run-adapter`); the deferred README editorial slimming; any
  product route or pipeline gate policy (no blocking severity, threshold, or
  verdict changes; the gates keep proving exactly what they prove today).
  No public API route changes — nothing BREAKING.
