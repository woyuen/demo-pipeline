# Design

## Context

See proposal.md for motivation. The audit against the four control surfaces (identities, dependencies, runners, artifacts) found the pipeline at the verification level already: no static secret exists anywhere (the registry password is the platform's per-job ephemeral token), every image is a digest-pinned identity from one shared file, evidence is signed and digest-addressed, and the promotion audits its evidence set before the copy. What is missing is four structural controls, and this change builds on the layout `reorganize-ci-layout` creates — every path below is the post-reorg home (`ci/common/...`, `ci/gitlab/`, `.github/scripts/`).

## Goals / Non-Goals

**Goals:**

- A compromised offline-capable scanner cannot exfiltrate: its invocation has no network.
- Nothing executes in the GitHub adapter that was not explicitly authorized (actions), and no token scope is ever inherited (permissions).
- One commit state, one pipeline, on both providers.
- The pipeline's own definition files are owner-governed, with the platform protections documented as operator actions.

**Non-Goals:**

- Any change to the gates' blocking policies, the product, or the application sources.
- Any new container image, tool release, or digest to maintain: the governance gate is stdlib Python on the already-pinned Python image.
- Deciding the recorded rejections (below) differently — the bounds that justify each rejection are part of this design's deliverable.

## Decisions

### D1: Network isolation of the offline-capable gates

The set classification, committed as data (per provider, asserted by the wiring suites):

| Gate | Offline-capable? | Mechanism |
| --- | --- | --- |
| secrets (Kingfisher) | yes — offline by design | isolated invocation |
| iac (Trivy, bundled checks) | yes | isolated invocation |
| sast (Semgrep, prefetched rules) | yes | provision step (rule set) + isolated scan |
| sca, vex (Grype, run's database artifact) | yes | provision step (installer) + isolated scan |
| cbom-repo, cbom-merge (cdxgen, cyclonedx-cli) | yes | provision step (installer) + isolated scan |
| grype-db, docker-build, sbom, cbom-image, sign, docker-promote | no — networked by design | excluded, documented |

- **GitHub:** the invocation composite gains a `network` input; the scan invocation passes the isolation flag (`--network none`) to the inner container. The five installer-chained invocations split into two steps: a networked provision step (the installer, writing into the mounted bin/cache directories — warm after the first run of a version) and the isolated scan step. The scan container's runtime dependencies travel in the staged bin directory: the shared libraries (`LD_LIBRARY_PATH`) and the runtime's own data — measured on the first hardened run (2026-12-10), the .NET-based cyclonedx-cli initializes ICU from the `icudt*.dat` data file, staged flat beside the binary and reached over `ICU_DATA`, without which the validation aborts ("Could not load ICU data. UErrorCode: 2"). The configuration-scan job converts from the job-container form to the runtime-invocation form (the proven fallback shape on this adapter) so its scan can be isolated; the conversion is a measured platform fact re-proven on the change's first run — and its first measurement (2026-12-10) proved the contract rule that follows: the preparations' computed argv carries **repo-relative paths only**, because the runtime-invocation container mounts the workspace at a different root than the preparation's (`--ignorefile` absolute at preparation time died with "ignore file not found" inside the tool container).
- **GitLab:** GitLab's Docker executor has no per-job network mode — and
  the runner's configured `network_mode` is global to the helper and
  build containers alike (verified in the runner source, 2026-12-10:
  `createHostConfig` serves both), so a runner isolated enough to scan
  would be too isolated to clone: the dedicated network-isolated runner
  the change first wired is refuted at the source level, before any
  platform run. The committed decision is the honest cheaper answer:
  **every offline-capable gate is the GitLab residual** with its reason —
  the five installer-chained containers (provision and scan cannot split
  inside one container) and the two clean scans (no per-job network mode
  exists). The considered alternative stays recorded, unwired: a
  dedicated runner whose custom Docker network is egress-filtered at the
  host (nftables: `gitlab.com` only) — the helper survives, the scanners
  cannot exfiltrate past the allowlist.
- **Residual:** GitLab's five installer-chained pinned-Alpine job containers (sast's `apk` install, sca, vex, cbom-repo, cbom-merge) cannot split provision from scan inside one container; they are the committed residual set with that reason — recorded beside the isolated set, asserted by the suites, never silent.

### D2: The adapter governance gate (actions + token posture)

One stdlib-only gate module (`ci/common/gates/`, in the `check_digests` pattern) validates the GitHub workflow files against two committed data files:

- the **action allowlist** — the SHA-pinned platform actions (`actions/checkout`, `actions/cache`) and the local composite paths (`./.github/actions/*`). Any other `uses:` fails, named with file and reference. Pinned is not authorized: the allowlist is the decision, the pin is the integrity.
- the **grants map** — job name to exact scope set. Workflow-level permissions must be empty; every job must declare exactly its map entry.

The gate fails closed naming the file, the job, and the reason; it has no report-only outcome. It runs as a check-stage job on **both** adapters (the wiring parity requires the twin), and a local gate entry mode chains the same validation into the pre-commit hook — the same command, no provider boundary. Hermetic tests run it against fixture workflows: a conforming fixture passes; each deliberately bad sample (an unlisted action, a job without a permissions block, a scope outside the map) fails naming the offender.

### D3: One pipeline run per commit state

- **GitHub:** `on: push: branches: [<default>]` plus `pull_request`. The per-ref concurrency stays — it already cancels successive runs of the same ref; the missing piece was the push/pull_request twin, which the branch filter closes.
- **GitLab:** the documented dedup recipe — `workflow: rules` with the merge-request pipeline, the default-branch branch pipeline, and `when: never` when a merge request is open. Merge-request pipelines also make the diff base resolve, so the diff-scoped gates get real baselines.
- **Documented asymmetry:** a change-request run promotes under the platform's change-request SHA (the merge-commit SHA on GitHub; the source-branch tip on GitLab); a trunk run promotes under the trunk SHA on both. The published tag always identifies exactly what that run built and scanned.
- **Documented tradeoff:** a branch push without an open change request starts no pipeline — the feedback moves to the change request, the correct arbitrage for a chain this heavy.

### D4: Pipeline-path governance

A committed `.github/CODEOWNERS` (the one location both platforms read) covers both adapters' definitions, the provider-agnostic core, and the guard and gate tests. The README's operator-actions section (the Auto-cancel precedent: settings a commit cannot flip are documented as operator actions with their settings path) gains: required owner review on the pipeline paths (GitHub ruleset or branch protection; GitLab protected-branch merge checks), GitLab protected runners assigned to the registry-writing jobs, GitLab's Token Access limited to this project, and the GitHub organization-level action allowlist as the platform-native complement of D2. A hermetic coverage check fails when a pipeline-critical path lacks an owner entry.

## Provider adapter boundary (files this change touches)

| Role | Files |
| --- | --- |
| Provider-agnostic | the governance gate module and its two data files; the isolation-set data file; the guard and gate tests |
| GitLab-specific | the root `workflow: rules`; the two clean job containers' network declarations; the job module entries of the governance job |
| GitHub-specific | the three workflows' permission blocks and trigger filter; the invocation composite's `network` input; the two-phase provision steps; the governance job in the analysis cluster |

## Testing: unit / integration / e2e split

- **Unit (hermetic pytest, offline):** the governance gate over fixture workflows (conforming fixture passes; each bad sample fails naming the offender); the CODEOWNERS coverage check over fixtures; the isolation-set data conformance. Parse-only, deterministic by construction.
- **Integration (hermetic pytest, offline):** the two wiring suites gain the parse-level assertions — the empty permission default with exact map grants, the allowlist confinement, the isolation flags on the isolated set, the trigger policy — each verified against a deliberately non-conforming sample; the invocation-argv tests (stubbed container runtime) assert the isolation flag is passed to the inner container.
- **End-to-end:** `pnpm ci:local` re-runs the GitLab adapter including the governance job and the network declarations (structural). The behaviors that need a platform — an isolated invocation cannot reach a host; one run per commit state — are the change's recorded platform measurements, verified on the next real runs before archive.

## Pinned versions and digests

None added. The governance gate runs on the already-pinned `PYTHON_IMAGE` (the `ci/common/tools/tool-images.env` entry, unchanged); the update mechanism is unchanged — an explicit, reviewable change that bumps the tag, resolves the new digest, and re-runs every gate it feeds. The composite's new input and the network declarations pin nothing. Local Semgrep and Kingfisher runs keep consuming the same digest-pinned images as CI from the same single file.

## OIDC trust flow

Unchanged. The documented platform facts stand: the registry token endpoint authenticates HTTP Basic credentials only, so no OIDC id_token exchange exists for registry credentials, and the signing path stays the in-step ephemeral key pair with offline verification. This change narrows the existing token's default (nothing inherited) and deduplicates triggers; it adds no identity flow and no issuer, audience, or subject claim.

## Rejected alternatives

- **The promotion's `regctl artifact put` with a custom artifact type**
  (the amended D4 of the prune-transient-artifacts change): measured
  three times on the GitLab Container Registry (2026-12-10) —
  `MANIFEST_INVALID: unknown media type`, first with the custom type as
  the layer's label, then with a standard layer label (the registry's
  `artifactType` field itself is validated against its allowlist; the
  falco/flux/fleet issues are the same class), and third with the field
  left unset: with the default manifest media type, regctl builds a
  config and fills `artifactType` with its default
  `application/vnd.unknown.config+json` ("using default value for
  artifact-type is not recommended"), a type outside GitLab's allowlist
  (which carries `application/vnd.unknown.config.v1+json`, not this
  one). The kept shape: the key under a digest-named tag with only
  standard media types, the config's media type declared explicitly as
  the cosign artifact's `application/vnd.oci.image.config.v1+json`
  (registry-allowlisted), which keeps `artifactType` unset; the
  fresh-output check reads the blob back byte for byte.
- **The key as a cosign attestation**: `cosign attest` validates its
  `--type` against cosign's own fixed predicate vocabulary and rejects
  custom URIs ("invalid predicate type", measured 2026-12-10) — the two
  allowlists (the GitLab registry's, cosign's) leave no custom-typed
  artifact route; the digest-named tag carries the identity instead.
- **Build/push split** (dependency post-install scripts run in a job that holds registry write): the credential at risk is the per-job ephemeral token — revocable at job end, read-only on a fork — so the blast radius is already bounded and demonstrated. The split would break the documented registry-as-transport decision and add an artifact-carrying image transport; the residual is accepted and recorded here.
- **Human approval on the promotion** (GitHub protected environments, GitLab protected tags with approvals): automated fail-closed gates with zero humans are this project's thesis; the settings are noted as operator options only.
- **A durable signing trust root** (a long-lived key, or a registry-pinned public key): it contradicts the no-long-lived-credentials principle the ephemeral per-run key already solves; the consumption path (verify against the run's published public key, recorded beside the promoted tag) is documented instead.
- **zizmor adoption:** its findings overlap the repository's own guards (the image-pinning rule, the wiring suites, this change's governance gate), and it would add another image to the digest refresh set.
- **A checksum-pinned pnpm installer:** the npm registry's transport integrity is the same trust chain Node's own distribution uses; the marginal gain does not pay for a new installer variant.
- **Blanket network isolation:** the excluded gates are networked by design (the database download, the base-image pulls, the registry pull and push, the signature upload, the promotion copy).
- **Per-tool networked prefetch jobs on GitLab** (to isolate the five installer-chained job containers): five new jobs and five new handoffs for a bounded residual — the committed residual set is the honest cheaper answer.
- **Converting GitLab's installer-chained jobs to runtime invocations:** it would contradict the uniform pinned-Alpine execution decision their job containers embody.

## Risks / Trade-offs

- [Two-phase splits add one step to five GitHub jobs] → the provision step is cached across runs and measured in seconds; its cost is recorded on the change's first platform run.
- [The pinned emulator may not support the job container's network mode] → measured-fact task with a contingency: the declaration stands either way, the suites assert it, and the platform run is the behavioral proof.
- [`permissions: {}` requires every job to declare] → that is the design, not a risk: the governance gate fails closed naming any job without a block, so the omission is loud, never a silent inherited scope.
- [WIP branches lose pre-change-request pipelines] → documented tradeoff (D3); the heavy chain's cost was the reason to make it.
- [The fork behavior could shift with the trigger change] → it does not: a fork's pull request keeps its read-only token, and the registry chains keep failing closed exactly as documented.
- [A new pipeline job on both adapters] → the wiring suites' union lists update in the same slice that adds the governance job, keeping parity enforced throughout.

## Migration Plan

Slices in order, each keeping the suites green: the governance gate (fixture tests, module, real-tree red) → the posture application (permissions blocks, grants map, suites' expectations) → the gate's pipeline wiring (check-stage job on both adapters, local entry, parity) → the trigger policy (both adapters, offline assertions) → GitHub isolation (composite input, two-phase splits, iac conversion) → GitLab isolation and the committed residual data → CODEOWNERS and the operator-actions documentation → the full verification. Rollback is reverting slice commits; no data or generated state is involved.
