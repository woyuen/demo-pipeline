# Spec Delta

## MODIFIED Requirements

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

### Requirement: Tools execute through shared one-line wrappers
Every gate's tool invocation SHALL live in a committed wrapper under `ci/`
that every provider adapter calls identically. The adapter YAML SHALL carry
no tool flags, severity thresholds, or exit-code mapping of its own. A
wrapper SHALL hold no validation of its inputs: it word-splits the arguments
its preparation computed, runs the tool, maps the exit code, and records
evidence. A wrapper MAY verify artifacts its own job just produced (the
signing driver's fetched attestation bundles). A committed wrapper is
required only where logic exists: a pass-through invocation of a gate
module is not a wrapper's job — the adapter calls the preparation (and the
digest guard) directly as the gate module, with only the import path set
inline (`PYTHONPATH=ci python3 -m gates.<module>`).

#### Scenario: Adapter holds no invocation logic
- **WHEN** the provider adapter is inspected
- **THEN** every gate job's script is a single call into a file under `ci/`, a pnpm script, or the gate module itself through the pinned interpreter with only the import path set inline (`PYTHONPATH=ci python3 -m gates.<module>`), with no inline command substitution or computed assignment, and no tool flags or thresholds appear inline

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
