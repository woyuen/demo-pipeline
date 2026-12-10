# Spec Delta

## ADDED Requirements

### Requirement: Transient artifacts expire at the earliest safe window
Two artifact classes exist: transient ones (gate contracts, transport copies
re-published by a consuming preparation, the GitHub database artifact) cross
a job boundary; evidence ones (gate reports, SBOM/CBOM/VEX documents,
attestation bundles, the public key, digest records) are the run's proof.
Transient artifacts SHALL expire one hour after upload on GitLab, SHALL
declare one-day retention on GitHub, and SHALL outlive the last consumer;
evidence artifacts keep the platform default.

#### Scenario: The GitLab transient set carries the one-hour expiration
- **WHEN** the GitLab stage modules are inspected
- **THEN** every artifact declaration that publishes only transient files — the four gate-contract preparations, the two transport bundles (`cbom-merge-prepare`, `supply-chain-sign-prepare`), and the VEX preparation contract — carries an expiration of one hour

#### Scenario: GitLab evidence keeps the platform default
- **WHEN** the GitLab stage modules are inspected
- **THEN** no artifact declaration that publishes evidence files carries any expiration

#### Scenario: The transient window outlives the promotion
- **WHEN** a transient artifact's declared window is compared with the pipeline's dependency graph
- **THEN** the window exceeds the point at which the promotion — the last consumer of the digest chain — downloads its inputs, so no `needs` download ever meets an expired artifact

#### Scenario: GitHub transient uploads declare the one-day fallback
- **WHEN** the GitHub stage workflows are inspected
- **THEN** every upload of a transient artifact declares a retention of one day, and no upload of an evidence artifact declares any retention

#### Scenario: Expiry changes no verdict
- **WHEN** a transient artifact expires after every declared consumer already ran
- **THEN** the run's recorded result stands unchanged and no evidence artifact is affected — expiration is a storage measure, never a gate

### Requirement: A cleanup run prunes exactly the transient artifacts of a completed GitHub run
GitHub has no sub-day retention, so a cleanup workflow SHALL run when any
stage workflow completes, whatever its conclusion, and SHALL delete exactly
the transient artifact names of that completed run — no other name and no
other run. Its failure SHALL be visible as its own failed run and SHALL NOT
alter the triggering run's recorded conclusion.

#### Scenario: Cleanup runs on success and failure
- **WHEN** a stage workflow completes, with either a success or a failure conclusion
- **THEN** the cleanup deletes that run's transient artifacts, and the run's evidence artifacts remain downloadable

#### Scenario: A failing gate keeps its evidence
- **WHEN** a gate fails and its reports are published, and the cleanup then runs
- **THEN** the failing gate's reports remain downloadable after the cleanup — only the transient names are deleted

#### Scenario: The cleanup deletes no other run
- **WHEN** the cleanup runs for a completed run
- **THEN** it addresses only that run's artifacts and no artifact of any other run

#### Scenario: A failed cleanup changes no verdict
- **WHEN** the cleanup itself fails
- **THEN** the triggering run's recorded conclusion stands unchanged and the cleanup's failure is visible as its own failed run

#### Scenario: The cleanup holds least privilege
- **WHEN** the cleanup workflow is inspected
- **THEN** it triggers on the four stage workflows' completion, grants itself only the artifact-management write permission at job level, and pins every action it uses by immutable reference

### Requirement: The artifact classification is one committed source
The transient/evidence classification SHALL live in one committed data file
under `ci/`, naming every transient artifact on both providers. It SHALL be
the cleanup's only deletion list, and the hermetic wiring suites of both
adapters SHALL assert that every artifact declaration in the GitLab stage
modules and every named upload in the GitHub workflows is classified and
matches it.

#### Scenario: Both adapters conform offline
- **WHEN** the wiring suites run offline against the committed pipeline definitions
- **THEN** every transient declaration carries its window, every evidence declaration carries none, and both match the committed classification

#### Scenario: An unclassified artifact fails the suites
- **WHEN** a stage module gains an artifact declaration with no classification entry
- **THEN** the wiring suites fail naming the unclassified declaration

#### Scenario: The conformance check is verified against a bad sample
- **WHEN** the wiring suites run against a deliberately misclassified sample (an evidence artifact marked transient, a transient declaration missing its window)
- **THEN** they fail naming the sample
