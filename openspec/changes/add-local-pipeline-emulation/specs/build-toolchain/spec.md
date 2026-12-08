# Spec Delta

## ADDED Requirements

### Requirement: The adapters run locally through pinned emulators
The repository SHALL provide committed local entries that run each provider
adapter's own pipeline files with a pinned emulator — `gitlab-ci-local` for
GitLab, `act` for GitHub — invoked through pnpm scripts with optional
job-name selection. Each entry SHALL be a thin policy-free wrapper under
`ci/` that composes the invocation and holds no gate flag, threshold, or
exit-code mapping of its own; no adapter file, gate module, execution
wrapper, or installer MAY change for the emulation.

#### Scenario: The local entry runs the repository's own adapter
- **WHEN** a local entry is inspected or run
- **THEN** it points the pinned emulator at the committed adapter files unchanged (`.gitlab-ci.yml` with its includes, `.github/workflows/*.yml`), and every emulated job runs the identical committed command its provider counterpart runs

#### Scenario: Job selection is passed through
- **WHEN** the local entry runs with job names as arguments, against a stubbed emulator
- **THEN** the emulator receives exactly those job names; with no argument it receives none, meaning every job

#### Scenario: The emulators are pinned like the local tooling
- **WHEN** the local tool pins are inspected
- **THEN** both emulators are pinned through the local tool manager with checksum-verified backend versions, and an unpinned or floating emulator reference fails the guard tests

### Requirement: Local emulation images are pinned in the single source
Every image the local emulation pulls — the emulator's runner-image mapping
and the throwaway local registry — SHALL be pinned as tag plus sha256 digest
in the single repository image file. The local entries SHALL read them from
there; no image digest literal MAY appear in a script, hook definition, or
package script.

#### Scenario: Single source of emulation image identity
- **WHEN** the local entries are inspected
- **THEN** they reference the emulation images through the pinned file's entries, and no `@sha256:` literal appears in the wrappers or `package.json`

#### Scenario: A missing emulation image entry fails closed
- **WHEN** a local entry runs and the pinned file lacks its emulation image entry
- **THEN** it exits non-zero naming the missing entry, and no emulator and no container starts

### Requirement: A local run claims structure, not platform facts
A local emulation run SHALL exercise the adapter's structure only — the
needs graph, the contract transport (dotenv artifacts consumed as data), the
unchanged committed wrappers, and fail-closed behavior. A green local run
SHALL NOT be presented as proof of the platform's measured behavior: the
runner accommodations, the file-command permissions, the cache semantics,
and the job token's real permissions are proven on real provider runs only.

#### Scenario: The fidelity boundary is documented
- **WHEN** the committed documentation describes the local emulation
- **THEN** it states what a local run proves (the graph, the contract transport, the wrappers, fail-closed) and that platform facts are proven on real runs, not locally

#### Scenario: A failing job fails the local run
- **WHEN** an emulated job's gate exits non-zero in a local run
- **THEN** the local run fails, and the jobs that need the failed job do not run

### Requirement: The local image build targets an ephemeral local registry
The local run of the image build SHALL push to a throwaway registry on a
loopback address, started and stopped by the local entry, with dummy
registry credentials composed at run time and passed only into the emulated
job environment. The committed build wrapper SHALL run unchanged, byte for
byte, and no real registry and no real credential MAY be involved.

#### Scenario: The local registry is started and stopped by the entry
- **WHEN** a local entry that includes the image build runs with a stubbed container runtime
- **THEN** it starts the pinned registry image on a loopback address, exports that address and dummy credentials as the emulated job's registry variables, and stops the container when the run ends

#### Scenario: No real credential exists locally
- **WHEN** the committed files and the composed job environment are inspected
- **THEN** the local registry credentials are dummy values composed by the wrapper at run time, appear in no committed file, and address no registry outside the loopback interface

#### Scenario: The build wrapper is unchanged
- **WHEN** the change is inspected
- **THEN** the image build wrapper is byte-for-byte identical to the one the GitLab and GitHub jobs run, and the local entry reaches it only through the emulator's scheduling of the adapter's own job

### Requirement: Local emulation entries fail closed and stay out of the hooks
Each local entry SHALL guard its prerequisites fail-closed before any
emulator runs — the container runtime reachable, the pinned emulators and
emulation images resolvable — naming what is missing. The guards SHALL be
tested hermetically, with the container runtime and the emulators stubbed,
offline and deterministically. The git hooks SHALL NOT invoke the emulators:
the pre-commit and pre-push gates keep running through the committed local
gate entry.

#### Scenario: Missing container runtime fails closed
- **WHEN** a local entry runs and the container runtime is not reachable
- **THEN** it exits non-zero naming the runtime, and no emulator and no container starts

#### Scenario: The guards are hermetic
- **WHEN** the local entries' guard tests run with outbound network unavailable
- **THEN** they pass with the container runtime and the emulators stubbed, and no test pulls an image or starts a container

#### Scenario: The hooks stay fast
- **WHEN** the hook configuration is inspected after the change
- **THEN** no hook command invokes an emulator, and the pre-commit and pre-push gates still run through the committed local gate entry unchanged
