# Spec Delta

## ADDED Requirements

### Requirement: The GitHub adapter runs one workflow per push
The repository SHALL ship exactly one GitHub workflow triggered by push
and pull_request — a caller composing reusable workflow files — so every
job of the adapter executes in a single run and each job is declared
exactly once. The reusable files SHALL be cut along the dependency graph:
one carries the jobs that consume neither the staged image digest nor the
vulnerability database, the other the jobs that consume either; every
job-level dependency edge SHALL live inside one file, and the caller SHALL
sequence only the workflow units and the promotion. The union of the
reusable files' jobs SHALL be job-for-job the union of the GitLab stage
templates — the same names, the identical commands, the same dependency
edges to the transitive equivalent — and the image chain SHALL start at
run start, so the image is staged while the analysis gates still run. The
promotion SHALL be a job of the caller: it SHALL need both workflow units,
download its complete audited evidence set by name from the same run, and
run the committed audit wrapper unchanged.

#### Scenario: One run composes the adapter
- **WHEN** the workflow files are parsed
- **THEN** exactly one workflow declares the push and pull_request triggers and calls the reusable files, and every reusable file declares only the call trigger — no stage mirror runs standalone

#### Scenario: Parity on the union
- **WHEN** the reusable files' jobs are compared with the four GitLab stage templates
- **THEN** each template job appears exactly once across the reusable files with the identical pnpm script, gate-module call, or committed `ci/` wrapper, and no tool flag, severity threshold, or exit-code mapping is written inline

#### Scenario: Scheduling mirrors the GitLab graph
- **WHEN** the caller and the reusable files' dependency graphs are parsed
- **THEN** every job-level edge lives inside one reusable file, the image build and the vulnerability-database prefetch declare no upstream and start at run start, the supply-chain unit's jobs need the image build through in-file edges, and the caller-level promotion needs both workflow units — the image chain overlaps the analysis gates exactly as the GitLab `needs:` graph does

#### Scenario: Every producer runs once
- **WHEN** a run's jobs are inspected
- **THEN** no job body is duplicated across files: the image build, the prefetch, and each analysis-gate pair are declared once and execute once per run

#### Scenario: A fork's pull request fails the registry chains closed
- **WHEN** a fork's pull request runs the adapter
- **THEN** the read-only token fails the image build's registry authentication, the analysis cluster still runs and publishes its evidence, and the digest, signing, and promotion chains never start

### Requirement: Repeated workflow steps are shared composite actions
The adapter's repeated step patterns — the pinned-image runtime invocation,
the Node setup, the evidence publication, the by-name evidence download —
SHALL live as local composite actions under `.github/actions/`,
parameterized by inputs. Each composite SHALL hold no gate flag, severity
threshold, or exit-code mapping of its own; the workflows SHALL pass the
digest-pinned image reference to the invocation composite as an input
carrying the identical entry of the single pinned image file. A local
composite action is referenced by its in-repo path and is reviewed with
the commit that changes it — the documented exception to SHA-pinning
external actions (a repository-local file carries no external reference
to pin; the same tracking-pin class as the PyYAML apk package).

#### Scenario: The composites hold no policy
- **WHEN** a composite action's steps are inspected
- **THEN** they name no tool flag, severity threshold, blocking mode, or exit-code mapping, and every gate invocation remains the single committed command the GitLab counterpart runs

#### Scenario: The image literal stays single-source
- **WHEN** the workflows' invocation composites are inspected
- **THEN** every image input value is the identical pinned entry of `ci/tool-images.env`, the repository-owned Semgrep rule covers the composite input form, and a bare or floating input fails the scan and the wiring suite

#### Scenario: One artifact per evidence producer
- **WHEN** a job produces several evidence files, or a consumer downloads them
- **THEN** the evidence producer publishes one named artifact carrying the files, and the consumer's by-name download restores the same file layout into `reports/` — the promotion's file-based audit unchanged

### Requirement: The vulnerability-database prefetch is declared within the run
On GitHub Actions a job's dependencies SHALL be declared within its own
workflow. The run's single prefetch job SHALL live in the workflow file
whose jobs consume the vulnerability database, so the prefetch precedes
its consumers exactly as the single-pipeline graph does on GitLab. The
prefetch SHALL restore the shared 24-hour cache entry and SHALL publish
the database it produced — with the `GRYPE_DB_OK` verification contract
it writes beside the same verification — as named, run-scoped artifacts,
failing closed when it produced none. Its consuming jobs SHALL download
those artifacts by name; the preparations SHALL validate the published
verification contract, and the execution jobs SHALL consume the database.
The same-run handoff SHALL NOT ride the cache service: the platform
carries a saved cache entry only to the next run — measured twice, on the
runs of 2026-12-04 and on this change's first run — so the cache is used
only between runs and the job-to-job handoff rides artifacts.

#### Scenario: The prefetch is a declared need within the run
- **WHEN** the reusable files' dependency graphs are inspected
- **THEN** the dependency-scan preparation and the image-scan preparation each need the run's single prefetch job, and each scan job needs both its preparation and that prefetch

#### Scenario: A failed prefetch fails the run closed
- **WHEN** the run's prefetch job fails
- **THEN** the consuming preparations and scans never run and the run fails

#### Scenario: The single prefetch is transport only
- **WHEN** the prefetch job is inspected
- **THEN** it runs the identical prefetch script both providers run, holds no severity threshold or other gate policy of its own, and applies no verdict

#### Scenario: The same-run handoff is deterministic
- **WHEN** the run's prefetch job has produced a database, whatever the shared cache entry's state (never written, being written by a concurrent run, or its save failed)
- **THEN** the consuming preparations and scans read that database — the prefetch publishes it, with its verification contract, as run-scoped artifacts its consumers download by name

#### Scenario: The cache carries only the next run
- **WHEN** a job saves a cache entry and a job of the same run restores it
- **THEN** the restore misses — the platform's measured fact (the runs of 2026-12-04, and this change's first run: every same-run handoff restore missed) — so no same-run handoff is wired through the cache, and the cache carries only the cross-run shared entries (the 24-hour database window, the release tarballs, the rule set, the pnpm store)

#### Scenario: A handoff restore miss fails closed
- **WHEN** a consuming preparation finds no handoff artifact (a failed upload, a wrong name, or a producer that never ran)
- **THEN** the preparation exits non-zero naming the missing contract, and the gate's tool never runs

#### Scenario: A prefetch that produced no database publishes no handoff
- **WHEN** the prefetch's database directory holds no file at publication time
- **THEN** the prefetch job fails, writes no verification contract, and uploads no handoff artifact — the consuming gates never run on a missing database

#### Scenario: A stamp without a database is treated as missing
- **WHEN** the prefetch's cache location holds a fresh stamp and no database file (a partial restore, or a save a failed consumer job's post-step still wrote)
- **THEN** the prefetch downloads the database instead of passing the empty cache on — the stamp is not the database

#### Scenario: An update that leaves no database fails closed
- **WHEN** the update exits 0 without leaving a database file in the cache location (its 'no update available' path writes nothing)
- **THEN** the prefetch fails naming the empty cache, writes no stamp and no contract, and reports success only when the database is verifiably there

#### Scenario: A fresh shared entry still skips the download
- **WHEN** the prefetch's restore finds a shared cache entry younger than 24 hours
- **THEN** the prefetch performs no download and publishes the shared cached database as its run's handoff entry, and its consuming gates read it

### Requirement: The GitLab adapter runs locally through a pinned emulator
The repository SHALL provide a committed local entry that runs the GitLab
adapter's own pipeline files with a pinned emulator — `gitlab-ci-local`
over `.gitlab-ci.yml` with its includes — invoked through a pnpm script
with optional job-name selection. The entry SHALL be a thin policy-free
wrapper under `ci/` that composes the invocation and holds no gate flag,
threshold, or exit-code mapping of its own; no adapter file, gate module,
execution wrapper, or installer MAY change for the emulation. The GitHub
adapter has no local emulator: its structure is enforced by the hermetic
wiring suite, and its platform facts are proven on real runs.

#### Scenario: The local entry runs the repository's own adapter
- **WHEN** the local entry is inspected or run
- **THEN** it points the pinned emulator at the committed GitLab adapter files unchanged, and every emulated job runs the identical committed command its provider counterpart runs

#### Scenario: Job selection is passed through
- **WHEN** the local entry runs with job names as arguments, against a stubbed emulator
- **THEN** the emulator receives exactly those job names; with no argument it receives none, meaning every job

#### Scenario: The emulator is pinned like the local tooling
- **WHEN** the local tool pins are inspected
- **THEN** the emulator is pinned through the local tool manager with a checksum-verified backend version, and an unpinned or floating emulator reference fails the guard tests

## MODIFIED Requirements

### Requirement: Every job runs in its pinned image
Every workflow job SHALL run its gates inside the same digest-pinned
image its GitLab counterpart uses, declared as the literal identical
entry of `ci/tool-images.env` — for the container-hosted jobs (the
platform rejects the `env` context in `container.image`), for the images
invoked through the container runtime, and for the image inputs the
invocation composites receive alike. The wiring suite SHALL enforce the
parity entry-for-entry.
Where GitHub's runner cannot host that image as a job container (a musl
base or a shell the runner cannot drive), the job SHALL execute the same
image through the container runtime on the runner, with the committed
scripts running inside it unchanged.

#### Scenario: Single source of image identity
- **WHEN** the workflow's image declarations are compared with `ci/tool-images.env`
- **THEN** every image reference — each job container, each runtime invocation, and each invocation composite's image input — is the identical pinned entry of the variable its job maps to, and the workflow declares no workflow-level image `env` block

#### Scenario: Gates execute inside the pinned image
- **WHEN** a job whose pinned image cannot host the runner's job shell runs
- **THEN** the job runs on the GitHub-hosted runner, invokes the same pinned entry through the container runtime, and the committed scripts execute inside that container — no gate ever runs outside a pinned image

#### Scenario: Pinned images pass
- **WHEN** every workflow job's image reference, including every composite input value, is the literal pinned entry
- **THEN** the image-pinning rule reports no finding for the workflow

### Requirement: GitHub adapter wiring is enforced by hermetic tests
A hermetic test suite SHALL parse the caller and the reusable workflow
files and enforce the adapter contract: the union of the reusable files'
jobs is job-for-job the union of the four GitLab stage templates (same
names, identical commands, same dependency edges to the transitive
equivalent, each job declared once), single-command gate steps, the
policy-freedom of every composite action and the in-repo path whitelist
for their references, env-image parity with the pinned file including the
invocation composites' image inputs, least-privilege permissions including
the job-scoped registry writes, the image-pulling jobs' scoped read, and
the caller-level promotion's scoped write, the declared baseline variable
on the diff-scoped preparations, the prefetch needs of the database
consumers, the handoff artifacts (producers publish with the one-day
retention, consumers download by name, and no same-run cache entry
carries a handoff), the by-name evidence downloads of the
promotion, the concurrency declaration on the caller, and the digest
evidence published even on failure.

#### Scenario: The suite passes offline against the committed files
- **WHEN** the suite runs with outbound network unavailable
- **THEN** it passes while the workflow files conform to the adapter contract

#### Scenario: A non-conforming workflow fails the suite
- **WHEN** the suite's checks run against a deliberately non-conforming sample (a template job missing from the union or declared twice, a job that inlines a tool flag, a bare-tag container or composite input reference, a permission outside the job-scoped registry exceptions, a preparation missing its declared baseline variable, a database consumer missing its prefetch need, a handoff left as an artifact upload or saved under a key that omits the run identity, a promotion evidence download left out, a composite step carrying a gate flag or threshold)
- **THEN** the suite fails naming the defect

### Requirement: Local emulation images are pinned in the single source
Every image the local emulation pulls — the throwaway local registry —
SHALL be pinned as tag plus sha256 digest in the single repository image
file. The local entry SHALL read it from there; no image digest literal
MAY appear in a script, hook definition, or package script.

#### Scenario: Single source of emulation image identity
- **WHEN** the local entry is inspected
- **THEN** it references the emulation image through the pinned file's entry, and no `@sha256:` literal appears in the wrapper or `package.json`

#### Scenario: A missing emulation image entry fails closed
- **WHEN** the local entry runs and the pinned file lacks its emulation image entry
- **THEN** it exits non-zero naming the missing entry, and no emulator and no container starts

### Requirement: Transient artifacts expire at the earliest safe window
Two artifact classes exist on GitLab: transient ones (gate contracts and
the transport copies a consuming preparation re-publishes — the signing
preparation's validated-document set — plus the database prefetch's
verification contract) cross a job boundary; evidence ones (gate reports,
SBOM/CBOM/VEX documents, attestation bundles, the public key, digest
records) are the pipeline's proof. Transient artifacts SHALL expire one
hour after upload and SHALL outlive the last consumer; evidence artifacts
keep the platform default. On GitHub the same two classes exist with the
one-day floor as the transient retention: the handoffs — the gate
contracts, the CBOM transport bundle, and the database transport with its
`GRYPE_DB_OK` contract — ride run-scoped artifacts declared with
`retention-days: 1` (the platform's measured refusal of the within-run
cache), the evidence uploads keep the platform default, and the caller's
`prune-transients` job deletes the run's classified transients once both
units complete — whatever the conclusion, never altering it — so the
heavy transport's residency is the run's length; the separate cleanup
workflow stays deleted.

#### Scenario: The GitLab transient set carries the one-hour expiration
- **WHEN** the GitLab stage modules are inspected
- **THEN** every artifact declaration that publishes only transient files — the gate-contract preparations, the transport bundle of `supply-chain-sign-prepare`, and the prefetch's verification contract — carries an expiration of one hour

#### Scenario: GitLab evidence keeps the platform default
- **WHEN** the GitLab stage modules are inspected
- **THEN** no artifact declaration that publishes evidence files carries any expiration

#### Scenario: The transient window outlives the promotion
- **WHEN** a transient artifact's declared window is compared with the pipeline's dependency graph
- **THEN** the window exceeds the point at which the promotion — the last consumer of the digest chain — downloads its inputs, so no needs download ever meets an expired artifact

#### Scenario: GitHub transient uploads declare the one-day fallback
- **WHEN** the GitHub workflow files are inspected
- **THEN** every upload of a transient artifact — the handoffs (the gate contracts, the CBOM transport bundle, and the database transport with its verification contract) — declares the one-day platform floor, and no upload of an evidence artifact declares any retention

#### Scenario: GitHub uploads evidence only
- **WHEN** the GitHub workflow files' evidence uploads are inspected
- **THEN** every evidence upload is a classified evidence identity carrying no retention override, and the only uploads besides them are the classified transient handoffs with the one-day retention

#### Scenario: The run prunes its transients
- **WHEN** both workflow units complete, with either conclusion
- **THEN** the caller's prune-transients job deletes exactly the artifacts the committed classification calls transient — the handoffs, not the evidence — and its failure is visible on the job's step without altering the run's recorded conclusion

#### Scenario: Expiry changes no verdict
- **WHEN** a transient artifact expires after every declared consumer already ran
- **THEN** the pipeline's recorded result stands unchanged and no evidence artifact is affected — expiration is a storage measure, never a gate

## REMOVED Requirements

### Requirement: A cleanup run prunes exactly the transient artifacts of a completed GitHub run
Removed outright: with every handoff riding a per-run cache entry there
is no transient artifact left on GitHub to prune, and the cache pool
evicts itself — the cleanup workflow, its `gh` client wrapper, its
`actions: write` frame, and its wiring suite leave the repository. The
transient-expiry requirement narrows to its GitLab half and gains the
GitHub evidence-only scenario.

### Requirement: The vulnerability-database prefetch is declared per workflow
Replaced by "The vulnerability-database prefetch is declared within the
run": with one workflow per push there is a single prefetch job, living in
the workflow file whose jobs consume the database; the replaced block's
transport scenarios carry over with the twin-specific wording dropped.

### Requirement: The adapters run locally through pinned emulators
Replaced by "The GitLab adapter runs locally through a pinned emulator":
act is removed with its accommodations, and the GitLab local entry remains
the single structural emulation.

### Requirement: The GitHub check workflow mirrors the GitLab check stage
Replaced by "The GitHub adapter runs one workflow per push": the check
jobs join the analysis cluster, with the union parity enforced by the
wiring suite.

### Requirement: The GitHub build workflow mirrors the GitLab build stage
Replaced by "The GitHub adapter runs one workflow per push": the build,
test, gate-logic, SAST and SCA jobs join the clusters (the SCA pair with
the run's single prefetch), with the union parity enforced by the wiring
suite.

### Requirement: The GitHub package workflow mirrors the GitLab package stage
Replaced by "The GitHub adapter runs one workflow per push": the image
build joins the supply-chain cluster and starts at run start; the digest
evidence, the per-job token mapping and the fork-safety consequence are
carried by the single-run requirement's scenarios.

### Requirement: The GitHub secure workflow mirrors the GitLab secure stage
Replaced by "The GitHub adapter runs one workflow per push": the secure
jobs join the supply-chain cluster; the promotion becomes a caller-level
job whose by-name evidence downloads and audit behavior the single-run
requirement states.

### Requirement: The secure workflow redeclares its cross-stage producers in-run
The twins existed to carry the promotion's audited producers across the
workflow-run artifact boundary; with one run per push there is no boundary
to carry them across, so the redeclaration and its twin-parity enforcement
are removed outright.
