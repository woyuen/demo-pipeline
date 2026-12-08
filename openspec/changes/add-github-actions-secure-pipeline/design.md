# Design

## Context

See proposal.md (Why). The three ports froze the GitHub adapter's patterns:
literal digest-pinned images (the platform rejects the `env` context in
`container.image`), contracts and evidence as named artifacts loaded as data
by `ci/load-contract.sh`, per-ref concurrency, measured hosting forms (job
`container:` where the image can host the job shell; the runtime fallback —
`docker run` of the same pinned image on the runner, workspace read-only,
only the writable directories mounted read-write over it), and the hermetic
wiring suite that freezes it all with non-conforming-mutation coverage. The
GitLab secure template (`ci/templates/secure.yml`) is ten jobs over four
preparation/execution chains plus the promotion, all against the staged
digest; `ci/run-docker-promote.sh` audits the complete evidence set in-job
before the copy. The one structural fact this port must resolve: GitHub's
artifacts end at the workflow boundary, and the promotion's audited evidence
spans what the check, build, and package runs produce on GitLab.

## Goals / Non-Goals

**Goals:**

- The `secure` stage on GitHub, job-for-job with the GitLab template, every
  committed wrapper byte for byte, the promotion auditing the complete
  evidence set from one run.
- The cross-stage producers (image build, database prefetch, the four
  analysis-gate pairs) redeclared in-run as twins — the measured `grype-db`
  precedent generalized — with the twins' parity itself enforced by the
  wiring suite.
- The least-privilege contract amended for the registry-writing and
  image-pulling jobs and enforced with mutation coverage.

**Non-Goals:**

- No change to any wrapper, installer, gate module, verdict, or blocking
  policy; no change to the GitLab adapter or its templates; no change to
  `check.yml`, `build.yml`, or `package.yml`.
- No new tool, tool version, or image pin (the CBOMkit-theia image is
  already pinned); no action pin beyond the four SHAs the other workflows
  already carry.
- No OIDC and no keyless signing on either provider: the registry endpoint
  authenticates HTTP Basic credentials only, so no token exchange is
  attempted anywhere; the in-job ephemeral key pair is the signing path.
  When authentication fails — a fork's read-only token — the job fails
  closed at the login, exactly like any missing credential.
- No cross-run artifact transport, no reusable-workflow orchestration, no
  single-pipeline restructure (all rejected in D1); no hook or local-entry
  change (the fast pre-push gate is untouched).

## Decisions

**D1 — One workflow per stage: `secure.yml`, cross-stage producers as
in-run twins.** The port continues the convention the three measured ports
froze (one workflow per GitLab stage; the suite's descriptors stay
one-to-one) and resolves the run-scoping wall the way the build port
already resolved its one cross-workflow need: redeclare the producer inside
the run. `secure.yml` therefore opens with seven twins — `docker-build`
(the byte-identical copy of the package job: buildah build, `:staging`
push, digest recording), `grype-db` (the prefetch twin), and the four
analysis pairs (`sast-prepare`+`sast`, `secrets-prepare`+`secrets`,
`sca-prepare`+`sca`, `iac-prepare`+`iac`) — followed by the ten secure-stage
jobs. Rejected alternatives:

- *Cross-run artifact download* (query the API for the sibling workflows'
  runs on the same commit, download their artifacts by run id): it puts
  computed matching logic in the adapter (the adapter contract forbids
  inline command substitution and computed assignment), it races the
  sibling workflows that start concurrently on the same event (no
  wait-for-completion primitive within a run — it would need retry loops),
  and PR merge-commit matching is fragile. Determinism is the product; a
  racy handoff is a defect here.
- *Reusable-workflow orchestration* (`uses:` the three workflow files from a
  secure orchestrator, one run, zero duplication): architecturally the
  cleanest GitHub-native answer, but an unmeasured composition pattern —
  the calling job's permission ceiling reshapes the frozen least-privilege
  contract, the three standalone triggers would have to retire (or the
  duplication returns anyway), and act's support for reusable workflows is
  unknown. This repo freezes a pattern only after a real run measures it.
- *One workflow for all four stages* (the literal GitLab-pipeline twin):
  overrides the D1 convention three measured ports froze, rewrites three
  workflow files the wiring suite pins entry-for-entry, and mixes four
  stage templates in one parity pair.
- *Absorbing `package.yml`* (docker-build lives once, inside `secure.yml`):
  saves one parallel ~3-minute build per commit but deletes a workflow
  measured the same day, contradicts its own recorded role ("the future
  `secure`-stage port downloads it by name"), and reworks the suite's
  descriptors and the README's stage mapping. Keeping it costs one parallel
  build while leaving every measured file untouched — additive beats clever
  here (KISS).

**D2 — Registry: ghcr.io with the per-job workflow token, scoped at job
level.** The mapping the package port measured: `CI_REGISTRY=ghcr.io`,
`CI_REGISTRY_IMAGE` the literal lowercase ghcr path, `CI_REGISTRY_USER` from
the actor, `CI_REGISTRY_PASSWORD` from the per-job token — plus
`CI_COMMIT_SHA` from the run's commit for the promotion. Job-scoped
permissions only: `packages: write` on the three registry-writing jobs
(`docker-build`, `supply-chain-sign` — Cosign pushes the attestation
bundles and the signature into the registry — and `docker-promote`);
`packages: read` on the two image-pulling jobs (`cbom-image`,
`supply-chain-sbom`). Workflow-level stays `contents: read`; every other
job inherits it. Rejected: a stored PAT or fine-grained token as a
repository secret (a long-lived credential — the rule the whole pipeline is
built on); OIDC exchange (Non-Goals); promoting into the GitLab registry
from GitHub (again a stored credential).

**D3 — Hosting forms: the measured shapes, carried over verbatim.** The
Python preparations (`cbom-merge-prepare`, `supply-chain-vex-prepare`,
`supply-chain-sign-prepare`, and the twins' four preparations) run as
`container:` jobs on the pinned Python image. The twins copy their
standalone counterparts' measured shapes exactly — `docker-build` the
package job's runtime fallback (entrypoint cleared, the
`seccomp=unconfined`+`apparmor=unconfined` pair, workspace read-only,
`reports/` read-write over it), `sast`/`secrets`/`sca`/`iac` the build and
check jobs' runtime invocations and container forms (including the
full-history checkouts the diff-scoped twins measured as required), and
`grype-db` the build job's twin (shared-key restore with prefix fallback,
run-scoped artifact publication, no cache save of its own). The secure
jobs follow the same two forms: the shell-less executions (`cbom-repo`,
`cbom-merge`, `supply-chain-sbom`, `supply-chain-vex`, `supply-chain-sign`)
run as the grype-db shape — the pinned Alpine base through the container
runtime, installer and wrapper chained in one invocation, only the report
and cache directories mounted read-write; the jobs whose image can host the
job shell (`cbom-image` on the pinned theia image, `docker-promote` on the
pinned skopeo image) run as `container:` jobs with the entrypoint cleared
(the `iac` job's trivy precedent). The one platform fact the first run
must still measure is whether theia hosts as a container job (the trivy
precedent says yes; the runtime fallback is the documented alternative if
the runner refuses). Either way the wrappers are untouched.

**D4 — Twins are copied, and the copy is enforced.** Hand-copying seven
jobs invites drift, so the wiring suite learns a twin-parity check: each
twin's run steps, container image, and mapped env keys must equal its
standalone counterpart's in `package.yml`/`build.yml`/`check.yml`, parsed
and compared entry-for-entry, with the twins' non-conforming mutations
exercised like every other check. Rejected: YAML anchors (GitHub Actions
does not support them); generating the twins from a shared source at run
time (computed adapter logic, D1).

**D5 — Contracts, documents, and the digest travel as named artifacts.**
Every handoff uses the transport the ports already froze: the preparation's
dotenv uploads as a named artifact, the consumer downloads it by name and
loads it as data through `ci/load-contract.sh`. The image chain consumes
the twin's `image-digest`/`image-digest-contract` artifacts — the exact
by-name handoff the package port promised — and the CBOM documents, SBOM
set, matched reports, and signing evidence each upload under their own
names (`if: always()`), so a failing gate keeps its evidence and the
promotion downloads the wrapper's complete audited set by name into
`reports/` before the audit runs. No contract carries a credential
(passwords reach tools through the job environment only).

**D6 — The `grype-db` twin: third of its kind.** The check workflow's twin
maintains the shared 18-hour cache entry; the build's and the secure
workflow's twins restore it (shared key, prefix fallback) for the
skip-download and publish the database they produced as the run-scoped
artifact their consumers download by name — carrying no save of their own,
so a lost save costs a redundant download, never a fail-closed consumer
(the measured handoff of `fix-grype-db-cache-handoff`).

**D7 — Verification levels.** No product code changes, so the unit /
integration / e2e pyramid is untouched; this change's verification is three
legs, the same shape every port used:

- *The hermetic wiring suite* (offline, deterministic): static parsing is
  the right level because the adapter's contract IS its file structure —
  job-for-job parity, the twin set and twin parity, permissions, artifact
  and loader handoffs, concurrency. The deliberate bad samples are the
  in-memory non-conforming mutations (a missing twin, a promotion download
  left out, a permission outside the exceptions), so every check is
  observed failing before it is trusted.
- *The local emulation* (`pnpm ci:local:gh <job>`): act already cannot run
  the container-hosted jobs or the JavaScript action steps (the standing
  measured limitation the ports recorded), and this workflow is almost
  entirely those forms plus registry authentication. The leg is attempted
  and its measured refusal recorded as a comment amendment, exactly as the
  package port did; it proves nothing here and claims nothing.
- *One real run*: the only place the platform facts exist. It freezes the
  hosting form of `cbom-image`, the same-run ghcr pull behavior, Cosign's
  writes, and the promotion copy as measured comments — and the archive
  gate requires the secure-stage verdicts observed both passing and
  blocking on their deliberate samples before the change closes.

**D8 — Pins, their single source, and local parity.** Every image reference
in the workflow is the literal tag@sha256 entry of `ci/tool-images.env` —
the single shared source (Semgrep 1.187.0, Kingfisher 2.6.0, Trivy 0.76.2,
Buildah v1.41.5, Skopeo v1.25.1, Alpine 3.24.2, Python 3.13-slim,
CBOMkit-theia 1.1.2) — and the wiring suite enforces the parity
entry-for-entry, with the repository-owned Semgrep rule refusing any bare
or floating reference; a digest update is an explicit reviewable change
(bump the tag, resolve the digest, re-run every gate it feeds). The
workflow's action pins are the same four resolved commit SHAs the other
workflows carry (`actions/checkout`, `upload-artifact`,
`download-artifact`, `actions/cache` plus its `restore` form for the
prefetch twin), refreshed by the README's documented procedure. Local
Semgrep and Kingfisher runs keep consuming the same identities through the
committed local gate entry (`mise` pins the interpreter, the entry runs the
CI images), and the act emulation invokes these same pinned literals — no
local path changes in this change.

## Risks / Trade-offs

- [A sibling job's `packages: read` token may not pull the package the
  `docker-build` twin pushed seconds earlier in the same run] → the one
  genuinely unmeasured fact; if the pull is refused the pulling jobs fail
  closed (named, no partial evidence) and the README gains the operator
  line, like the GitLab-side project settings already documented.
- [The pinned theia image may refuse the job-container form] → the trivy
  precedent says entrypoint-cleared container jobs work; the pre-designed
  fallback is the runtime-invocation shape, wrapper untouched either way,
  measured and frozen in comments on the first run.
- [Runner compute grows: the analysis gates and the image build run twice
  per commit] → the accepted price of the run-scoped boundary (user
  decision, this change's D1); the twins run parallel to the secure chain,
  so the workflow's wall clock stays bounded by its own critical path (the
  image build and the sign chain).
- [Twin drift: the copies age while their originals evolve] → D4's
  twin-parity check fails the suite on any entry-level divergence.
- [The promotion's by-name downloads are many steps] → verbose but
  declarative, parsed and enforced by the suite; a computed download loop
  would put logic in the adapter (the thing the contract forbids).

## Migration Plan

Additive: one new workflow file, the suite's descriptor and two new check
shapes (twin parity, permission extensions), README. Rollback: delete
`secure.yml` and the suite additions — nothing consumes them yet, and the
other three workflows never changed.

## Open Questions

Deferrable to the first real run, none of them changes the specs or the
task breakdown: whether theia hosts as a container job or needs the runtime
fallback; whether the same-run ghcr pull needs any one-time package
setting; whether Cosign's attestation push works against a freshly created
package without operator action.
