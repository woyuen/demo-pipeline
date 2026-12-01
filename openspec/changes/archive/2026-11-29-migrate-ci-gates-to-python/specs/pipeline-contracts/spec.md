# Spec Delta

## Purpose

Defines how every pipeline gate runs: a preparation step validates inputs and
writes a data-only contract, the tool executes through a shared one-line
wrapper, verdicts chain through the consumers of the evidence, and the same
steps run locally without a pipeline.

## ADDED Requirements

### Requirement: Preparation validates inputs and writes the contract
Each gate's preparation SHALL validate every input it needs (job environment
values and artifacts of upstream jobs) and SHALL fail closed, naming what is
missing, before any tool runs. On success it SHALL write the gate's contract
as a dotenv artifact consumed by the execution job.

#### Scenario: Missing input blocks before the tool runs
- **WHEN** the preparation runs without a required input
- **THEN** it exits non-zero naming the missing input, and the gate's tool is never invoked (a stub tool log stays empty)

#### Scenario: Valid inputs produce the contract
- **WHEN** the preparation runs with every required input present and valid
- **THEN** it exits 0 and the contract file exists, carrying the validated values for the execution job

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
Every gate's tool invocation SHALL live in a committed wrapper under `ci/`
that every provider adapter calls identically. The adapter YAML SHALL carry
no tool flags, severity thresholds, or exit-code mapping of its own.

#### Scenario: Adapter holds no invocation logic
- **WHEN** the provider adapter is inspected
- **THEN** every gate job's script is a call into a file under `ci/` or a pnpm script, and no tool flags or thresholds appear inline

#### Scenario: A second adapter reuses the same wrappers
- **WHEN** another provider is wired
- **THEN** its adapter calls the same wrapper files unchanged, byte for byte, and no gate logic is rewritten for it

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
invoked by the hooks with the same arguments the pipeline uses.

#### Scenario: The local entry chains the gate steps
- **WHEN** the local entry runs a gate
- **THEN** it performs the same input validation, invokes the same tool wrapper, and fails closed with the same messages as the pipeline jobs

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
