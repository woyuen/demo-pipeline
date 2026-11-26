# Spec Delta

## ADDED Requirements

### Requirement: Provider adapter boundary
The pipeline configuration SHALL be a thin provider adapter: a single
`.gitlab-ci.yml` that declares stages, wires jobs to the provider-agnostic
scripts under `ci/` and to the pnpm scripts, and carries no scan, gate, or
threshold logic of its own. Wiring a second provider SHALL require adding or
replacing the adapter file only, with no change to the `ci/` scripts or the
pnpm command surface.

#### Scenario: YAML holds no gate logic
- **WHEN** `.gitlab-ci.yml` is inspected
- **THEN** every scanning or gating step it runs is a call to a script under `ci/` or a pnpm script, and no severity threshold, exit-code mapping, or scanner invocation is written inline in the YAML

#### Scenario: Gates are the same commands used locally
- **WHEN** the pipeline runs the lint, test, secret, or analysis gate
- **THEN** it invokes the same `pnpm` script or `ci/` script the local hooks invoke, with no provider-specific variant

### Requirement: Adapter schema is validated before commit
The GitLab CI adapter SHALL be validated against the GitLab CI schema in the
pre-commit hook whenever a file matching `*gitlab-ci*.yml` is staged. The
check SHALL use the pinned `check-jsonschema` builtin `vendor.gitlab-ci`
schema, SHALL run offline, and SHALL block the commit on any schema error,
naming the offending keys.

#### Scenario: Valid adapter commits
- **WHEN** a staged `*gitlab-ci*.yml` file conforms to the GitLab CI schema
- **THEN** the check exits 0 and the commit proceeds

#### Scenario: Invalid adapter blocks the commit
- **WHEN** a staged `*gitlab-ci*.yml` file has an unknown top-level job key or a malformed job field
- **THEN** the check exits non-zero, names the offending keys, and the commit aborts

#### Scenario: Non-matching files skip the check
- **WHEN** only files that do not match `*gitlab-ci*.yml` are staged
- **THEN** the schema check does not run

### Requirement: Adapter images are digest-checked
Every `image:` in the pipeline and its includes SHALL be an immutable
`tag@sha256` identity, in both the inline (`image: value`) and mapping
(`image: {name: value}`) forms. The check is a repository-owned Semgrep rule
(`ci/semgrep/pipeline-images.yml`) added as a second config to the existing
SAST gate, so the hook and CI enforce it identically. A variable reference
(`$VAR`) is accepted, because the root `variables:` block carries the pinned
digest. A bare or floating tag SHALL fail the gate.

#### Scenario: Bare pipeline image is rejected
- **WHEN** the pipeline or an include declares an `image:` (inline or `name:` form) with a bare or floating tag
- **THEN** the SAST gate exits non-zero and the finding names `gitlab-ci-image-tag-digest`

#### Scenario: Pinned or variable images pass
- **WHEN** every `image:` is `tag@sha256` or references a variable
- **THEN** the rule reports no finding and the gate exits 0

#### Scenario: A job key is not an image line
- **WHEN** a job whose name contains `image` (for example `image-build:`) has no `image:` key
- **THEN** the rule reports no finding

### Requirement: Images referenced through variables
Every `image:` the pipeline pulls SHALL come from a variable defined once in
the root `variables:` block, whose value is the digest-pinned reference in
`ci/tool-images.env` (`NODE_IMAGE`, `SEMGREP_IMAGE`, `KINGFISHER_IMAGE`).
Defining the reference once avoids repeating the digest across job modules.

#### Scenario: Module references the root variable
- **WHEN** a module declares `image: $NODE_IMAGE` and the root defines it
- **THEN** the job runs with the pinned reference

### Requirement: Modular pipeline includes
The pipeline SHALL be split into a root `.gitlab-ci.yml` (stages, image
variables, includes) and job modules under `ci/templates/` pulled in through
`include: local:`. Every module SHALL be schema-valid on its own and SHALL be
covered by the image-pinning rule, so a bare tag in any include fails exactly
as in the root.

#### Scenario: Root wires modules by include
- **WHEN** the root pipeline is inspected
- **THEN** it declares the stages and image variables and includes the modules under `ci/templates/`, with no job body of its own

#### Scenario: Rule covers included modules
- **WHEN** an included module declares a bare tag
- **THEN** the SAST gate reports it

### Requirement: Node jobs share a frozen-install template
Every Node.js job SHALL pull its environment from a single hidden template
(`.node`) with `extends:`, which installs the pinned pnpm, keeps the pnpm
store inside the project, and runs a frozen install against the committed
lockfile, with a cache keyed on that lockfile. Scanner jobs and shell-only
guards SHALL NOT extend the template, so they never install Node
dependencies.

#### Scenario: Node job installs before running
- **WHEN** a Node job (lint, build, test) runs on a clean runner
- **THEN** it installs the pinned pnpm and installs dependencies from the lockfile before its command runs

#### Scenario: Scanner and guard jobs skip the install
- **WHEN** the secret, analysis, or image-guard jobs run
- **THEN** they do not extend `.node` and start no Node dependency install

### Requirement: Ordered pipeline stages
The pipeline SHALL declare four ordered stages — a checks stage (lint,
secrets, IaC scan), a build-and-test stage (build, test, SAST, SCA), an image
stage (image build), and a security stage (container scan, DAST,
supply-chain) — and each job SHALL belong to exactly one of them. A job in a
later stage SHALL NOT start until every earlier-stage job it depends on has
succeeded.

#### Scenario: Stage order is enforced
- **WHEN** a job in an earlier stage fails
- **THEN** jobs in later stages do not run and the pipeline fails

#### Scenario: Every job has a stage
- **WHEN** `.gitlab-ci.yml` is parsed
- **THEN** every declared job names one of the four stages and no job is left in a default stage

### Requirement: Implemented gate jobs
The pipeline SHALL run, as real jobs, the gates whose tooling exists: lint via
`pnpm lint`, the secret scan via the existing `ci/secrets.sh` inside the
pinned Kingfisher image, `pnpm build`, `pnpm test`, and static analysis via the
existing `ci/sast.sh` inside the pinned Semgrep image. Each scanner job SHALL
receive `BASELINE_COMMIT` resolved by `ci/baseline-commit.sh`. A real job
SHALL exit non-zero, and therefore fail the pipeline, when its underlying
check fails.

#### Scenario: Clean pipeline passes
- **WHEN** every real job runs on a change with no lint, test, secret, or analysis finding
- **THEN** each job exits 0 and the pipeline succeeds

#### Scenario: Lint failure blocks
- **WHEN** `pnpm lint` fails
- **THEN** the lint job fails and the pipeline fails

#### Scenario: Test failure blocks
- **WHEN** `pnpm test` fails
- **THEN** the test job fails and the pipeline fails

#### Scenario: Secret finding blocks
- **WHEN** `ci/secrets.sh` reports a finding on a change since the baseline
- **THEN** the secrets job exits non-zero and the pipeline fails

#### Scenario: Analysis finding blocks
- **WHEN** `ci/sast.sh` reports a finding on code changed since the baseline
- **THEN** the SAST job exits non-zero and the pipeline fails

### Requirement: Diff-scoped baseline in the pipeline
The secret scan and the static analysis SHALL be limited to changes since a
baseline commit resolved by `ci/baseline-commit.sh` and injected as
`BASELINE_COMMIT`; when no baseline resolves the scan SHALL cover the full
history (secrets) or the whole tree (analysis). The pipeline SHALL NOT inject
an all-zero commit id as a baseline.

#### Scenario: Merge request uses the diff base
- **WHEN** the pipeline runs for a merge request
- **THEN** `BASELINE_COMMIT` equals the merge request diff base and only changes since it are reported

#### Scenario: Trunk checkout uses the merge base
- **WHEN** the pipeline runs on any checkout without a merge request diff base
- **THEN** `BASELINE_COMMIT` is the trunk merge-base and only changes since it are reported

#### Scenario: Unresolvable baseline scans everything
- **WHEN** no baseline resolves (shallow checkout with no usable trunk ref)
- **THEN** no `BASELINE_COMMIT` is injected and the gates scan the full history or whole tree, still failing on any finding

#### Scenario: All-zero commit id is never a baseline
- **WHEN** the platform would supply an all-zero commit id
- **THEN** no `BASELINE_COMMIT` is injected and the gate scans everything rather than using an invalid reference

### Requirement: Report artifacts are published
The secret and analysis jobs SHALL publish their SARIF reports
(`reports/kingfisher.sarif`, `reports/semgrep.sarif`) as pipeline artifacts
even when the job fails, so a failing gate leaves its evidence behind.

#### Scenario: Failing gate keeps its report
- **WHEN** the secrets or SAST job fails on a finding
- **THEN** the corresponding SARIF report is available as a pipeline artifact

#### Scenario: Passing gate keeps its report
- **WHEN** the secrets or SAST job passes
- **THEN** the corresponding SARIF report is available as a pipeline artifact

### Requirement: Deferred stages are inert
Stages whose tooling is not yet implemented SHALL be declared in their final
position but SHALL NOT be scheduled, so they never run and never fail a
pipeline. Each SHALL name the artifact it will later produce, and no image
reference for these tools SHALL be added to the pinned image file in this
change.

#### Scenario: Deferred jobs do not run
- **WHEN** any pipeline runs
- **THEN** no deferred job is scheduled and the pipeline outcome is unaffected by them

#### Scenario: Deferred jobs name their future artifact
- **WHEN** the deferred jobs are inspected
- **THEN** each names the artifact it will produce (for example the Trivy SARIF for the scans, the SPDX and CycloneDX SBOM and the OpenVEX and CycloneDX VEX for the supply-chain job)

#### Scenario: Deferred tools stay out of the pinned image file
- **WHEN** the deferred stages are inspected
- **THEN** the IaC scan, SCA, image build, container scan, DAST, and supply-chain jobs are declared and none of their tool images appears in `ci/tool-images.env`

#### Scenario: Digest guard stays green
- **WHEN** the digest guard runs after this change
- **THEN** it exits 0 because no deferred tool image was added to the pinned image file
