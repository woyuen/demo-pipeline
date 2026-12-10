# Tasks

## 1. The adapter governance gate (allowlist + token posture)

- [x] 1.1 Red: write the hermetic fixture tests for the governance gate — a conforming fixture workflow set passes; the deliberately bad samples fail naming the offender (an action outside the committed allowlist even when pinned by a full commit SHA, a job with no permissions block, a scope outside the grants map, a non-empty workflow-level default). Verify with `pnpm test:py`: the suite fails red because the gate module does not exist yet.
- [x] 1.2 Green: implement the stdlib-only governance gate module with its two committed data files (the action allowlist, the per-job grants map) so the fixture tests pass. Verify with `pnpm lint:py && pnpm test:py` green for the gate's module.
- [x] 1.3 Apply the identity posture to the committed workflows: workflow-level permissions become empty and every job declares its exact map grant (all three workflow files), with the wiring suites' posture expectations updated in the same slice. Verify with `pnpm lint:py && pnpm test:py` green, and the gate run directly over the committed workflows exits 0.
- [x] 1.4 Wire the gate into both adapters and the hooks: a check-stage job in the GitLab check module and its twin in the GitHub analysis cluster (both wiring suites' job unions updated), plus the local gate entry mode chained into the pre-commit hook. Verify with `pnpm test:py` green on both wiring suites, and the deliberately bad sample run through the local entry exits non-zero naming the offender.

## 2. One pipeline run per commit state

- [x] 2.1 Red: add the offline trigger-policy assertions to the wiring suites — the GitHub caller's push filter names the default branch, the GitLab root declares the dedup workflow rules (merge-request pipelines, default-branch branch pipelines, `when: never` on an open merge request). Verify with `pnpm test:py`: the assertions fail red against the current trigger declarations.
- [x] 2.2 Apply the policy: the push branches filter on the GitHub caller, the workflow rules in the GitLab root. Verify with `pnpm lint:py && pnpm test:py` green.
- [x] 2.3 Document the two tradeoffs where the adapters are documented: a branch push without an open change request starts no pipeline (feedback moves to the change request), and a change-request run promotes under the platform's change-request SHA (the merge-commit SHA on GitHub, the source tip on GitLab). Verify by reading the README's pipeline section: both tradeoffs are stated where the trigger policy is described.

## 3. Network isolation of the offline-capable gates

- [x] 3.1 Red: commit the isolation data (the per-provider isolated and residual sets) and write the suite assertions plus the invocation-argv tests (a stubbed container runtime) that every isolated-set invocation carries the isolation flag — a deliberately bad sample (an isolated-set invocation missing the flag) fails naming the gate. Verify with `pnpm test:py`: red against the current invocations.
- [x] 3.2 GitHub isolation: add the invocation composite's network input, convert the configuration-scan job to the runtime-invocation form, isolate the clean pair in one step (secrets, configuration), and split the five installer-chained invocations into a networked provision step plus an isolated scan step (static analysis, dependency scan, VEX matcher, repository CBOM, CBOM merge). Verify with `pnpm lint:py && pnpm test:py` green including the argv-level isolation assertions.
- [x] 3.3 GitLab isolation: declare the job container's network isolation on the two clean containers (secrets, configuration) and measure the pinned emulator's support — if unsupported, the declaration stands and the local-fidelity documentation says so. Verify with `pnpm test:py` green and `pnpm ci:local` running the secrets job green.
- [x] 3.4 Record the committed residual: the five installer-chained GitLab job containers (the static analysis `apk` install, dependency scan, VEX matcher, repository CBOM, CBOM merge) with their reason, asserted by the suites as data. Verify with `pnpm test:py` green including the residual assertions.

## 4. Pipeline-path governance

- [x] 4.1 Red then green: the CODEOWNERS coverage check fails first (no file); commit `.github/CODEOWNERS` covering both adapters' definitions, the provider-agnostic core, and the guard and gate tests. Verify with `pnpm test:py` green, and the bad fixture — a pipeline-critical path without an owner entry — fails the check naming the path.
- [x] 4.2 Write the README operator-actions section: required owner review on the pipeline paths (GitHub ruleset or branch protection; GitLab protected-branch merge checks), GitLab protected runners assigned to the registry-writing jobs, GitLab's Token Access limited to this project, and the GitHub organization-level action allowlist as the platform-native complement. Verify by reading the section: each action names its platform settings path, following the Auto-cancel operator-action precedent.

## 5. Integration verification

- [x] 5.1 Run the full local emulation over the hardened adapters, including the new governance job and the network declarations. Verify with `pnpm ci:local` exiting 0.
- [x] 5.2 Run the whole command surface on the final tree. Verify with `pnpm lint && pnpm lint:py && pnpm typecheck && pnpm test && pnpm test:py && pnpm build` all green.

## Workflow follow-up

- Platform measurements to record before archiving: exactly one pipeline per commit state on a branch with an open change request (both providers); the offline-capable GitHub gates passing with their network disabled; the provision steps' cost; the configuration-scan conversion's first run. The GitLab helper-under-`network_mode` measurement is withdrawn: the runner's network mode is global to the helper and build containers (verified in the runner source, 2026-12-10), so every GitLab offline-capable gate is the committed residual and no dedicated runner is wired.
- Confirm the governance gate has been observed both passing on the committed files and failing on its deliberately bad sample (tasks 1.3 and 1.4).
- Note in the archive that no new pinned version or digest entered the refresh set — the governance gate runs stdlib on the already-pinned Python image.
- Archive only after both providers' real runs are green with the hardened pipeline.
