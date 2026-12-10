# Proposal

## Why

An audit of both provider adapters against the four control surfaces of a secured pipeline — identities, dependencies, runners, artifacts — finds the pipeline already at the verification level (signed evidence, digest-addressed promotion, per-job ephemeral credentials, everything pinned). Four structural controls are still missing, and each is cheap relative to the isolation it buys: the offline-capable scanners run with unrestricted network egress (a compromised tool can exfiltrate); the GitHub workflows' action references are pinned but not authorized (pinned is not allowed); the workflow token's scopes are defaulted at workflow level rather than granted job by job (an undeclared job inherits read instead of nothing); and a push to a branch with an open pull request starts two pipelines that both build, scan, and promote (two registry tags for one logical change). The pipeline definition files themselves are governed by no committed ownership or documented platform protection.

## What Changes

Four implemented hardenings and a set of deliberately rejected further ones, recorded with their reasons:

- **Network isolation of the offline-capable scanners.** Every gate whose tool provably needs no network — the secret scan, the configuration scan, the static analysis, the dependency scan, the repository CBOM pass, the CBOM merge validation, the VEX matcher — executes its tool with network access disabled, through each provider's own mechanism. The installer steps that must fetch keep their network in a separate provision step. Gates that need the network by design (the database prefetch, the image build, the registry pullers, the signing push, the promotion) are excluded and documented; where a provider's hosting form cannot isolate a gate without new prefetch machinery, that residual is committed data, not silence.
- **GitHub adapter governance gate.** A stdlib-only Python gate validates the GitHub workflows against two committed data files: the allowed action references (the SHA-pinned platform actions and the local composites — anything else fails, named) and the exact per-job token grants. It runs as a check-stage job on both adapters and chains into the local hooks, so it blocks a commit and a pipeline identically.
- **Identity posture: nothing inherited.** The three GitHub workflows declare empty workflow-level permissions, and every job declares its exact grant from the committed map (checkout-only jobs `contents: read`; the registry writers `+ packages: write`; the staged-image pullers `+ packages: read`; the transient prune `+ actions: write`). A job without a permissions block fails the governance gate — an added job starts from zero token, not from an inherited default.
- **One pipeline per commit state.** GitHub restricts push triggers to the default branch and keeps `pull_request` for change requests; GitLab declares workflow rules — merge-request pipelines for change requests, branch pipelines for the default branch, and never both for the same state. A push to a branch with an open change request starts exactly one pipeline. The promotion keeps running on change-request pipelines (the platform's change-request SHA is the published tag); restricting promotion to the trunk is explicitly rejected below.
- **Pipeline-path governance.** A committed CODEOWNERS file covers the pipeline-critical paths, and the README documents the operator actions that turn ownership into enforcement on each platform: required owner review on those paths, GitLab protected runners for the registry-writing jobs, and GitLab's Token Access restriction.
- **Recorded rejections.** The design records why the build/push split, the protected environment with human approval, the durable signing key, zizmor adoption, and the checksum-pinned pnpm install are all rejected — each with the bound that makes the residual acceptable.

## Capabilities

### New Capabilities

None. Every added behavior extends an existing capability's territory: how gates execute (`pipeline-contracts`), and how the adapters and their guards behave (`build-toolchain`).

### Modified Capabilities

- `build-toolchain`: the workflow-token requirement moves from a read-only workflow default to the empty-default, per-job-exact-grant posture and the push trigger narrows to the default branch; the GitHub wiring-suite requirement gains the governance, allowlist, and isolation assertions; three requirements are added — the GitHub action allowlist (blocking), one pipeline run per commit state (both adapters), and pipeline-critical path ownership with its operator actions.
- `pipeline-contracts`: a requirement is added — the offline-capable gates execute network-isolated, with the committed per-provider isolated set, the fail-closed enforcement in both directions, and the committed residual set.

## Impact

- GitHub adapter: the three workflows' permission blocks and trigger filters; the invocation composite gains a network input; five installer-chained invocations split into a networked provision step and an isolated scan step; the configuration-scan job converts to the runtime-invocation form (the proven fallback shape) so its scan can be isolated.
- GitLab adapter: the job modules of the two clean-scan gates (secrets, configuration) declare network isolation; the root file gains workflow rules; the installer-chained Alpine job containers are the documented residual.
- Shared: a new stdlib-only governance gate module and its two committed data files (the allowlist and the grants map), wired as a check-stage job on both adapters and as a local hook entry; both wiring suites gain the new assertions; the guard tests for the isolation flags.
- Repository: a committed CODEOWNERS file; the README gains the operator-actions section.
- No application or API change: no route is touched, so nothing is BREAKING. No new security tool or container image is introduced — the governance gate is stdlib Python on the already-pinned Python image, so it adds no artifact beyond its verdict and contract.

## Out of Scope

- **The build/push split** (running dependency post-install scripts in a job that holds registry write): rejected — the credential at risk is the per-job ephemeral token (read-only on forks), and the split breaks the documented registry-as-transport decision while adding an artifact-carrying transport.
- **Human approval on the promotion** (GitHub protected environments, GitLab protected tags with approvals): rejected — automated fail-closed gates with zero humans are the demonstrated thesis; the platform settings stay noted as an operator option, never wired.
- **A durable signing trust root** (a long-lived key or registry-pinned public key): rejected — it contradicts the no-long-lived-credentials principle already solved by the ephemeral per-run key; the consumption path of the per-run public key is documented instead.
- **zizmor adoption**: rejected — its findings overlap the repository's own guards and it would add another image to the digest refresh set; recorded as a considered alternative.
- **A checksum-pinned pnpm installer**: rejected — the npm registry's transport integrity is the same trust chain Node's own distribution uses; the marginal gain does not pay for a new installer variant.
- **Network restriction for the registry-touching gates**: they are networked by design (database download, base-image pulls, registry pull/push, signature upload, promotion copy) — not a gap, a documented exclusion.
- Anything touching the product API, the application sources, or the existing gates' blocking policies.
