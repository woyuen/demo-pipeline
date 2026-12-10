# Design

## Context

See `proposal.md`. The four GitHub workflows mirror GitLab's four stage
*files*, but a GitLab stage file is cosmetic — `include:` merges all four
into one pipeline — while a GitHub workflow file is a hard run boundary.
The secure workflow's promotion needs the complete evidence set inside one
run, so the current adapter pays for the boundary with seven in-run twins
(duplicated image build, four duplicated gate pairs, a third prefetch).
GitHub's `workflow_call` is the missing include mechanism; with `act`
retired there is no tooling constraint left against using it. The
provider-agnostic surface (`ci/gates/`, `ci/run-*.sh`, `ci/lib.sh`, the
pnpm scripts) is untouched: the new files call the identical commands the
GitLab templates call.

The change is also forced by storage: the artifact quota is exhausted —
the handoffs (the run-scoped database transports, the gate contracts) and
the duplicated evidence are billed artifacts, resident for up to a day.
`actions/cache` is a separate, free pool with automatic eviction, and
inside one run it is a deterministic handoff; the GitLab side needs no
counterpart (verified 2026-12-10: its heavy transport already rides the
runner cache — on gitlab.com's hosted runners a GCS pool outside the
artifact quota, 14-day lifecycle, 5 GB archive cap — its contracts
self-expire in one hour, and its evidence is ~5 MB per pipeline).

## Goals / Non-Goals

**Goals**: exactly one run per push with every job declared and executed
once; the image chain still overlapping the analysis gates; the promotion
auditing the same evidence through the same wrapper; parity with the GitLab
templates enforced by tests (not by file organization); the measured
platform accommodations carried over unchanged; the wiring suite smaller
than what it replaces; the artifact storage reduced to the run's proof
only — every handoff riding the cache pool.

**Non-Goals**: any change to gate logic, contracts' content, evidence
formats, blocking policies, the GitLab adapter's shape (its artifact
discipline already holds the quota down: cache transport, one-hour
contract expiration, measured-small evidence), or the product; re-adding a
GitHub local emulator; the broader README editorial slimming (only the
sections this change rewrites).

## Decisions

**D1 — One run, two clusters, cut along the dependency graph.** The
caller `ci.yml` (`on: push, pull_request`) calls two reusable workflows;
nothing else triggers. The cut places every cross-job dependency edge
inside one file, which is what makes the caller's coarse
workflow-granularity `needs` harmless:

- `analysis.yml`: `lint`, `secrets-prepare` → `secrets`,
  `check-digests`, `iac-prepare` → `iac`, `build`, `test`, `gate-logic`,
  `sast-prepare` → `sast`. Nothing here consumes the staged digest or the
  database.
- `supply-chain.yml`: `grype-db` (the run's single prefetch),
  `docker-build`, `sca-prepare` → `sca`, `cbom-repo`, `cbom-image`,
  `cbom-merge-prepare` → `cbom-merge`, `supply-chain-sbom`,
  `supply-chain-vex-prepare` → `supply-chain-vex`,
  `supply-chain-sign-prepare` → `supply-chain-sign`. Every consumer of
  the digest and/or the database, all edges in-file (`cbom-image` and the
  SBOM catalogue need `docker-build`; the SCA and VEX chains need
  `grype-db`).
- Caller-level `docker-promote`: needs both workflow units, downloads the
  complete evidence set by name from the same run, runs
  `ci/run-docker-promote.sh` unchanged.

`docker-build`, `grype-db` and `cbom-repo` declare no upstream and start
at run start — the image is staged while the analysis gates still run
(the duration-optimization overlap survives), and no job waits on a whole
workflow it does not need. *Alternatives rejected*: four stage-mirror
reusables (the workflow boundary would force a second `grype-db` inside
the secure file and gate `cbom-repo` behind the image build — the
residuals the user rejected); one large workflow file (loses per-file
reviewability for ~zero further gain; with act gone, nothing forces it).

**D2 — Parity moves from file organization to the test suite.** The
wiring suite asserts that the union of the two cluster files' jobs is
job-for-job the union of the four GitLab templates: same names, identical
single-command steps, and the same dependency edges to the transitive
equivalent of the caller's two unit edges. The twin-parity machinery
(~97 references) is deleted with its object. This is the honest form of
the mirror: the *behavioral* contract is enforced; the *file layout*
follows the dependency graph.

**D3 — Composites factor the repeated steps; the image literal stays
single-source.** Four local composites under `.github/actions/`:
`node-setup` (checkout, store cache keyed on the lockfile, pinned pnpm
install), `image-run` (the measured runtime-invocation shape: entrypoint
cleared, workspace read-only, the writable mounts pre-created runner-owned,
env passed by name — parameterized by the image input, the env list, and
the chained script), `publish` (upload with `if: always()` and the
retention class as inputs), `fetch` (download by name into `reports/`).
Every composite is policy-free; the image input value is the identical
literal entry of `ci/tool-images.env`, and the repository-owned Semgrep
rule plus the wiring suite cover the input form (a bare or floating input
fails both). A local composite is referenced by in-repo path — reviewed
with the commit that changes it — the documented exception to
SHA-pinning, the same tracking-pin class as the PyYAML apk package: a
repository-local file carries no external reference to pin. The four
external actions (checkout, upload-artifact, download-artifact, cache)
keep their full-SHA pins.

**D4 — Evidence-only artifacts, one per producer.** The only uploads left
are the evidence producers; multi-file producers upload one named
artifact (`image-digest` carrying `image-digest.txt` + `image.env`, `sbom`
carrying the three documents, `matcher` carrying the four reports,
`cosign-bundles`, `pushed-image`), consumers download by name into
`reports/` restoring the same layout — the promotion's file-based audit is
untouched. The CBOM merge job's validated document is published once as
`cbom-merged` (reclassified evidence) and consumed directly by the sign
preparation and the promotion; the GitHub-only `cbom-validated` re-upload
disappears, matching the GitLab shape. `ci/transient-artifacts.list`
shrinks to these evidence identities, and both providers' wiring suites
enforce it as today — on GitHub the assertion becomes: every upload is
classified evidence, and no transient identity is uploaded at all.

**D5 — The handoffs ride run-scoped artifacts; the platform refuses the
within-run cache.** Measured twice: the runs of 2026-12-04 (recorded in
the former `build.yml` — even a save key one workflow alone declares left
the consumers without the database) and the first single-run run of this
change (every handoff restore missed: `load-contract` named the missing
contract, the sca preparation named the missing `grype-db-ok`) prove the
same platform fact — **the cache service carries a saved entry only to
the NEXT run**; a job-to-job same-run handoff is what
`upload`/`download-artifact` exist for. The handoffs — the gate contracts,
the CBOM transport bundle, and the database transport with its
`GRYPE_DB_OK` verification contract — therefore travel as run-scoped
artifacts, the transport measured green on 2026-12-09:

- producers upload with `retention-days: 1` — the platform's retention
  floor, the residency bound; consumers download by name into the same
  `reports/` layout; a failed producer uploads nothing and its consumers
  never run (`needs:`); the loaders and preparations fail closed naming
  the missing handoff.
- The quota relief rests on the single-run restructure itself: one run
  instead of four, one prefetch instead of three, evidence one artifact
  per producer — and the caller's `prune-transients` job (the gh client's
  one tracking dependency, the PyYAML apk precedent) deletes the
  run's classified transients once both units complete, whatever their
  conclusion, so the heavy database transport's residency is the run's
  length, not the one-day floor. The evidence set is measured small.
  The prune's step carries `continue-on-error`: a fork's read-only token
  cannot delete (the one-day retention remains the bound there), and a
  failed prune never alters the run's conclusion — storage hygiene,
  never a gate.
- The shared cross-run caches keep their semantic keys — the 24-hour
  database window, the release tarballs, the rule set, the pnpm store.
  The cache is used only where it works: between runs.
- *Alternatives rejected*: keeping the per-run cache handoff (refuted by
  the platform twice); the consumers reading the shared 24-hour entry
  directly (a cold start fails the gates closed and weakens the
  prefetch-before-consumers determinism — a supply-chain-database spec
  re-arbitration for no measured need); leaving the handoffs to the
  one-day retention alone (the heavy database transport resident for a
  day per push was the quota's last strain — the user's arbitration
  after the first real run).

**D6 — `act` is removed; the GitLab emulation remains the structural
proof.** Deleted: `ci/local-github.sh` (201 lines, most of them
accommodations for act's JavaScript-action and container limitations),
`test/gates/test_local_github.py`, `pnpm ci:local:gh`, the
`aqua:nektos/act` pin in `mise.toml`, the `ACT_RUNNER_IMAGE` and
`ACT_NODE_IMAGE` entries in `ci/tool-images.env`, and the README's act
sections. `pnpm ci:local` (gitlab-ci-local over the same committed
wrappers) keeps proving the needs graph, the contract transport, and
fail-closed behavior; the GitHub adapter's structure is enforced by the
hermetic wiring suite, and its platform facts by real runs — exactly the
fidelity boundary the specs already state. *Alternative rejected*:
keeping act for the new caller — act does not support `workflow_call`,
and the user has decided the real pipeline takes precedence over the
emulator.

**D7 — The prior change's GitHub side lands here.** The preparations in
the new shape validate the prefetch's `GRYPE_DB_OK` contract (the
database travels in the per-run cache entry, downloaded — as cache — only
by the execution jobs), and the `sast` job carries the rule-set cache
step keyed on `ci/semgrep-rules.list` — both specified by the
`supply-chain-database` and `build-toolchain` deltas of
`degrease-pipeline-logic`, implemented there on GitLab and here on GitHub
with the cache transport this design states.

## Pinned versions and digests

Nothing new is pinned. Image identity stays single-source in
`ci/tool-images.env` (the `ACT_*` entries leave it with act); the caller
and clusters reference the identical literals, including through the
`image-run` composite's input; release versions and committed digests
stay in `ci/tool-versions.list`; the external actions in use (checkout,
upload-artifact, download-artifact, cache) keep their full-SHA pins; the
local emulator stays `aqua:firecow/gitlab-ci-local`
with its checksum-pinned backend. Refresh procedures are unchanged except
that "the job image references of the four GitHub workflows" becomes
"the two cluster files and the caller".

## Test split

The center of gravity is the rewritten wiring suite
(`test_gates/test_github_adapter_wiring.py`): a hermetic YAML parse
asserting the union parity, the composite policy-freedom and path
whitelist, the image-input parity, least privilege including the
caller-level promotion, the prefetch needs, the by-name promotion
downloads, the single trigger set, and the classification conformance
(evidence-only uploads; every handoff declared as a per-run exact-key
cache entry naming the run and restoring without a `restore-keys`
fallback; no transient upload anywhere) — with its deliberately
non-conforming samples updated (a missing or duplicated template job in
the union, an inline tool flag, a bare-tag container or composite input,
a permission outside the job-scoped exceptions, a composite step carrying
a gate flag, a handoff left as an artifact upload, a handoff cache key
without the run identity). The GitLab local entry's guard tests are
untouched; the gates' own pytest suites are untouched (no gate logic
changes). `test_github_cleanup_wiring.py` is deleted with its object.
What no offline test can prove — `workflow_call`'s composition semantics,
the token's propagation into called jobs, the artifact visibility across
called units, the cache save/restore timing across called units — is
measured on the first real run and frozen as platform facts, the
project's standing discipline; the escalation path if the platform
refuses something is documented in the risks.

## Risks / Trade-offs

- [`workflow_call` platform facts are unmeasured here (token and
  permission propagation into called workflows; artifacts and cache
  entries across called units sharing the run's namespace)] → measured on
  the first real run; the risky surface is deliberately small (the
  promote is a plain caller job; the called jobs' own shapes are the ones
  already measured); if a platform fact refuses the composition, the
  documented fallback is merging the two clusters into the caller — no
  twins return in any variant, because the run boundary, not the file
  count, was the problem.
- [A handoff cache save can fail (the cache pool has its own size cap,
  and a full pool refuses the save)] → OBSOLETE with the measured
  platform fact: the cache does not carry same-run handoffs at all (D5);
  the handoffs ride run-scoped artifacts, whose upload failure fails the
  producing job visibly.
- [Cache eviction (14 days of no access) could theoretically drop a
  handoff between save and restore] → the save and restore are adjacent
  in one run's `needs` chain — minutes apart; a mid-run eviction is not a
  realizable window, and the miss path fails closed anyway.
- [The caller's `needs` is workflow-granular — a job-level edge that
  crosses a file would become a race] → the cluster cut is audited by
  the wiring suite: every `needs` edge must resolve within one file, and
  a cross-file edge fails the suite by construction.
- [Per-stage independent conclusions disappear (one red run, like
  GitLab's `on_job_failure: all`)] → accepted deliberately: the four
  independent conclusions were an artifact of the file split, not a
  designed guarantee, and single-run semantics restores parity with the
  GitLab pipeline the adapter mirrors.
- [Composites add a mechanism between the YAML and the commands] → each
  is policy-free, small, and parameterized by data; the wiring suite
  whitelists exactly the four local paths; the alternative it replaces
  is ten copies of a fifteen-line invocation block plus fifty upload and
  download steps.

## Migration Plan

Land in one change, sequenced so every increment keeps the suites green:
(1) remove act and its accommodations (independent of the restructure);
(2) author the composites; (3) author the clusters and the caller,
rewrite the wiring suite against them (red on the old files' absence is
expected — the suite moves with the files in the same increment);
(4) delete the four stage workflows and the cleanup workflow with its
wrapper and suite; (5) rewrite the README's GitHub sections; (6) one real
run to freeze the composition facts and the cache handoff behavior.
Rollback is `git revert` — the old workflows return with the revert; the
classification file and wiring suite move with it.

## Open Questions

None — the cluster cut, the promote placement, the composites, and the
act removal were all explicitly arbitrated before capture.
