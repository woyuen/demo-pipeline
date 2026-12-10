# pipeline-contracts Specification

## Purpose

Defines how every pipeline gate runs: a preparation step validates inputs and
writes a data-only contract, the tool executes through a shared one-line
wrapper, verdicts chain through the consumers of the evidence, and the same
steps run locally without a pipeline.

## Requirements

### Requirement: Preparation validates inputs and writes the contract
Each gate's preparation SHALL validate every input it needs (job environment
values and artifacts of upstream jobs) and SHALL fail closed, naming what is
missing, before any tool runs. On success it SHALL compute every tool option
from the validated inputs and write the gate's contract as a dotenv artifact
whose values carry the complete tool arguments the execution job invokes;
every policy default (blocking mode, blocking severities) is computed here.

#### Scenario: Missing input blocks before the tool runs
- **WHEN** the preparation runs without a required input
- **THEN** it exits non-zero naming the missing input, and the gate's tool is never invoked (a stub tool log stays empty)

#### Scenario: Valid inputs produce the contract
- **WHEN** the preparation runs with every required input present and valid
- **THEN** it exits 0 and the contract file exists, carrying the complete computed tool arguments (every flag, threshold, target, and output path the execution job passes to the tool)

#### Scenario: Policy defaults live in the preparation
- **WHEN** a gate runs with its policy variables unset
- **THEN** the contract carries the gate's default policy values computed by the preparation, and no execution job or wrapper applies a default of its own

#### Scenario: An argument that cannot be encoded fails the preparation
- **WHEN** a committed input would become a tool argument containing whitespace (an ignore-file entry, a scan target)
- **THEN** the preparation exits non-zero naming the input and writes no contract

### Requirement: Contracts are data, never code
A contract SHALL be a dotenv file of single-line `KEY=VALUE` pairs. It SHALL
never be executed as shell code: the provider adapter injects its values as
job variables, and every consumer references them as quoted variables. A
value containing a line break SHALL fail the preparation that would write it,
naming the offending key.

#### Scenario: Line break in a value is rejected
- **WHEN** a contract value would contain a line break
- **THEN** the preparation exits non-zero naming the offending key and writes no contract

#### Scenario: The contract is consumed as variables
- **WHEN** the execution job runs after the preparation succeeded
- **THEN** it receives the contract's values as injected job variables, and no job sources or evaluates the contract file as shell code

### Requirement: Contracts carry no secrets
A contract SHALL carry only non-secret configuration. Credentials SHALL reach
tools only through the job environment or standard input, never through a
contract artifact, so a published contract can never leak a credential.

#### Scenario: No credential in a contract
- **WHEN** any contract artifact is inspected
- **THEN** it contains no password, token, or key material, and the registry password reaches the tool through the job environment or standard input only

### Requirement: Image references in contracts are immutable identities
Any image reference a preparation emits SHALL be a tag plus sha256 digest. A
bare or floating tag SHALL fail the preparation that received it, naming the
reference, instead of reaching a tool.

#### Scenario: Bare tag is rejected at preparation
- **WHEN** an input image reference carries no sha256 digest
- **THEN** the preparation exits non-zero naming the reference and writes no contract

#### Scenario: Digest reference passes through unchanged
- **WHEN** an input image reference carries a tag and a sha256 digest
- **THEN** the preparation succeeds and the contract carries the reference unchanged

### Requirement: Tools execute through shared one-line wrappers
Every gate's tool invocation SHALL live in a committed wrapper under
`ci/common/wrappers/` that every provider adapter calls identically. The
adapter YAML SHALL carry no tool flags, severity thresholds, or exit-code
mapping of its own. A wrapper SHALL hold no validation of its inputs: it
word-splits the arguments its preparation computed, runs the tool, maps the
exit code, and records evidence. A wrapper MAY verify artifacts its own job
just produced (the signing driver's fetched attestation bundles). A committed
wrapper is required only where logic exists: a pass-through invocation of a
gate module is not a wrapper's job — the adapter calls the preparation (and
the digest guard) directly as the gate module, with only the import path set
inline (`PYTHONPATH=ci/common python3 -m gates.<module>`).

#### Scenario: Adapter holds no invocation logic
- **WHEN** the provider adapter is inspected
- **THEN** every gate job's script is a single call into a file under `ci/common/`, a pnpm script, or the gate module itself through the pinned interpreter with only the import path set inline (`PYTHONPATH=ci/common python3 -m gates.<module>`), with no inline command substitution or computed assignment, and no tool flags or thresholds appear inline

#### Scenario: A second adapter reuses the same wrappers
- **WHEN** another provider is wired
- **THEN** its adapter calls the same wrapper files unchanged, byte for byte, and no gate logic is rewritten for it

#### Scenario: The wrapper trusts the preparation
- **WHEN** any execution wrapper is inspected
- **THEN** it holds no input validation, no presence checks on contract values, and no policy defaults; the tool receives exactly the arguments the preparation computed

#### Scenario: A wrapper invoked without its contract fails closed
- **WHEN** a wrapper runs without the preparation's values in its environment
- **THEN** the tool's own usage error fails the job non-zero, never an unfiltered or partially defaulted scan

#### Scenario: The signing driver keeps its fresh-output checks
- **WHEN** the sign driver fetches an attestation bundle after attaching it
- **THEN** a missing, empty, or non-in-toto bundle fails the job, and no input re-validation precedes the driver's command sequence

### Requirement: Shell-less tools run uniformly on the pinned base
Tools whose official images carry no shell a provider job can run (the
catalogue, matcher, and signing tools) SHALL execute in every provider pipeline
by installing their checksum-verified pinned releases onto the pinned alpine
base image through the shared installers. Their official images SHALL NOT be
referenced.

#### Scenario: Uniform execution across providers
- **WHEN** the pipeline definitions are inspected
- **THEN** the catalogue, matcher, and signing tools run through installer plus wrapper on the pinned alpine base, and no official tool image for them is referenced anywhere

### Requirement: Blocking verdicts are carried by exit codes
A tool's blocking outcome SHALL fail its execution job through the tool's own
exit status. No separate verdict job SHALL be required to turn a blocking
tool outcome into a pipeline failure.

#### Scenario: Blocking exit fails the job
- **WHEN** a tool exits non-zero on a blocking finding
- **THEN** its execution job fails, the pipeline fails, and the tool's report is still published as an artifact

### Requirement: Evidence verdicts chain through consumers
A gate's evidence SHALL be validated by the preparation of the job that
consumes it: the consuming preparation SHALL fail closed, naming the missing
or empty artifact. The promotion preparation SHALL audit the complete evidence
set — every expected report exists and is non-empty — before the promotion
runs. No standalone validate job SHALL exist for a gate whose consumer
already validates its evidence.

#### Scenario: Missing evidence surfaces at the consumer
- **WHEN** an artifact a downstream preparation consumes is missing or empty
- **THEN** that preparation exits non-zero naming the artifact and the pipeline fails

#### Scenario: The promotion audits the evidence set
- **WHEN** the promotion preparation runs
- **THEN** it verifies every expected report exists and is non-empty, and exits non-zero naming any that is not, before any promotion happens

### Requirement: Gates run identically without a pipeline
The same preparation, tool invocation, and evidence validation SHALL be
runnable locally through one committed Python entry, without job boundaries,
invoked by the hooks with the same arguments the pipeline uses. A local gate
SHALL run on the pinned local tooling alone — the mise interpreter and the
pinned dependencies of the project virtualenv — and SHALL NOT depend on an
ad-hoc install to rebuild any input it needs.

#### Scenario: The local entry chains the gate steps
- **WHEN** the local entry runs a gate
- **THEN** it performs the same input validation, invokes the same tool wrapper, and fails closed with the same messages as the pipeline jobs

#### Scenario: The local rule-set rebuild uses the pinned tooling
- **WHEN** the local static-analysis gate runs and the rule-set cache must be rebuilt
- **THEN** the rebuild uses only the pinned local tooling (the mise interpreter and the virtualenv's pinned dependencies) and no ad-hoc package installation

### Requirement: Gate tests are hermetic
The gate test suite SHALL run offline and deterministically: tool and network
dependencies SHALL be stubbed (downloads against a stub fetcher on `PATH`,
tools replaced by stub commands), and clocks SHALL be injected.

#### Scenario: Suite runs with no network
- **WHEN** the gate test suite runs with outbound network unavailable
- **THEN** it passes and exits 0

#### Scenario: A corrupted download fails the installer under test
- **WHEN** the installer test runs against a stubbed download whose checksum does not match the stubbed checksums file
- **THEN** the installer under test exits non-zero and installs nothing

### Requirement: Offline-capable gates execute network-isolated
A gate whose tool needs no network once its inputs are local — the secret
scan, the configuration scan, the static analysis, the dependency scan, the
repository CBOM pass, the CBOM merge validation, the VEX matcher — SHALL
execute its tool with network access disabled, through the provider's own
mechanism: the inner invocation's network on GitHub, the job container's
network mode on GitLab. A gate whose tool is networked by design — the
vulnerability-database prefetch, the image build, the SBOM catalogue and the
image CBOM pull, the signing push, the promotion copy — is excluded and
documented. Where a provider's hosting form cannot isolate a gate without
new prefetch machinery (GitLab's installer-chained job containers), the gate
is a committed residual on that provider: a committed data file names the
isolated set and the residual set per provider, and the wiring suites assert
both. The isolation blocks in both directions: an isolated-set invocation
missing its isolation flag fails the wiring suites, and an isolated
invocation that attempts an outbound connection fails its job. Provision
steps that must fetch (tool installers, the rule set, the database) keep
their network in a separate step from the isolated scan.

#### Scenario: Offline pass
- **WHEN** every gate of the committed isolated set runs on a change with no finding
- **THEN** each gate exits 0 with the tool's network disabled — its inputs are local (the checkout, the prefetched rule set, the run's database artifact)

#### Scenario: Isolation is asserted offline
- **WHEN** the wiring suites parse the adapters
- **THEN** every isolated-set invocation carries its provider's isolation flag, and a deliberately bad sample — an isolated-set invocation missing the flag — fails the suite naming the gate

#### Scenario: The isolation bites
- **WHEN** a deliberately networked command runs inside an isolated invocation (the bad sample)
- **THEN** it exits non-zero — the isolated tool cannot reach any host

#### Scenario: The residual is committed data, not silence
- **WHEN** a provider's hosting form cannot isolate a gate's invocation without new prefetch machinery
- **THEN** the gate appears in that provider's committed residual set with its reason, and the wiring suites assert the entry exists

#### Scenario: Provision keeps its network
- **WHEN** a gate's tool must be fetched or its inputs refreshed (a tool release, the rule set, the database)
- **THEN** the fetch happens in a separate provision step, and the scan invocation that follows is network-isolated
