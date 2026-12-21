# The decision log: the four arcs

The repository's judgment is not in a manifesto — it is in the archived
changes, each a dated OpenSpec record under
[`openspec/changes/archive/`](../openspec/changes/archive/). Together they
got this repository from an empty pnpm scaffold to the pipeline that
runs today. Flat, they are a directory; narrated, they are four arcs that
show how each decision was measured, reverted when wrong, and re-made on
evidence. This page is the narrative; the archives are the proof.

The arcs as a timeline — grouped by arc, not by calendar; the changes
interleaved in time:

```mermaid
timeline
    title The four arcs, change by change
    section Shell became Python gates
        2026-11-29 : migrate-ci-gates-to-python
        2026-12-01 : migrate-semgrep-rules-to-python
        2026-12-01 : orchestrate-gates-in-python
        2026-12-10 : reorganize-ci-layout
    section The GitHub adapter, refusal by refusal
        2026-12-04 : add-github-actions-build-pipeline
        2026-12-04 : add-github-actions-check-pipeline
        2026-12-08 : add-github-actions-package-pipeline
        2026-12-09 : add-github-actions-secure-pipeline
        2026-12-10 : github-single-run-adapter
        2026-12-10 : degrease-pipeline-logic
    section Speed, then isolation, then simplification
        2026-12-02 : single-scanner-fast-pipeline
        2026-12-02 : pipeline-duration-optimization
        2026-12-10 : harden-pipeline-isolation
        2026-12-10 : prune-transient-artifacts
    section The promotion tool, and the closed audit findings
        2026-12-09 : switch-promotion-to-regctl
        2026-12-13 : close-audit-findings
```

## Arc 1 — Shell became Python gates

The pipeline started as shell scripts doing validation inline: every
preparation's if-statements, every default, every fail-closed message
scattered through POSIX sh. The migration moved the judgment into a
stdlib-only Python package ([`ci/common/gates/`](../ci/common/gates/)) —
every gate preparation validates its inputs, fails closed naming what is
missing, and writes its contract as a dotenv artifact — and shell survived
only as thin, uniform execution wrappers.

- [`2026-11-29-migrate-ci-gates-to-python`](../openspec/changes/archive/2026-11-29-migrate-ci-gates-to-python/) — the core move: preparation logic out of the wrappers.
- [`2026-12-01-migrate-semgrep-rules-to-python`](../openspec/changes/archive/2026-12-01-migrate-semgrep-rules-to-python/) — the rule-set builder joined it.
- [`2026-12-01-orchestrate-gates-in-python`](../openspec/changes/archive/2026-12-01-orchestrate-gates-in-python/) — the gate chain itself orchestrated from Python.
- [`2026-12-10-reorganize-ci-layout`](../openspec/changes/archive/2026-12-10-reorganize-ci-layout/) — the layout that made the boundary physical: gates, wrappers, tools.

The payoff is hermetic: the gate logic is tested under pytest
(`pnpm test:py`) with no container, no network, and no wall clock.

## Arc 2 — The GitHub adapter earned its shape through measured refusals

The GitHub port was not a translation of the GitLab file — it was a series
of platform refusals, each measured, each answered in the next change:

- [`2026-12-04-add-github-actions-build-pipeline`](../openspec/changes/archive/2026-12-04-add-github-actions-build-pipeline/) — the first port; the shallow checkout lost the diff base and the platform's within-run cache refused the handoffs.
- [`2026-12-04-add-github-actions-check-pipeline`](../openspec/changes/archive/2026-12-04-add-github-actions-check-pipeline/) — the check-stage jobs arrived.
- [`2026-12-08-add-github-actions-package-pipeline`](../openspec/changes/archive/2026-12-08-add-github-actions-package-pipeline/) — the image chain; buildah's user namespaces refused inside the job container, the runtime-invocation form was born.
- [`2026-12-09-add-github-actions-secure-pipeline`](../openspec/changes/archive/2026-12-09-add-github-actions-secure-pipeline/) — the evidence chain; the ICU data file a fresh scan container lacks was measured and staged.
- [`2026-12-10-github-single-run-adapter`](../openspec/changes/archive/2026-12-10-github-single-run-adapter/) — four workflows became one run: the workflow-file run boundary collapsed into the `workflow_call` composition, one artifact per producer.
- [`2026-12-10-degrease-pipeline-logic`](../openspec/changes/archive/2026-12-10-degrease-pipeline-logic/) — the accumulated accommodations trimmed back to the measured minimum.

The result is job-for-job parity with GitLab, enforced entry-for-entry by a
hermetic wiring suite.

## Arc 3 — Speed → isolation → simplification

- [`2026-12-02-single-scanner-fast-pipeline`](../openspec/changes/archive/2026-12-02-single-scanner-fast-pipeline/) — the stage barriers serialized jobs with no data dependency between them; the pre-change pipeline ran ~8 minutes. Removing the barriers measured 6 min 05 s.
- [`2026-12-02-pipeline-duration-optimization`](../openspec/changes/archive/2026-12-02-pipeline-duration-optimization/) — the regime measured properly: cold 8 min 53 s, warm 4 min 56 s; the trivial image-flow pairs merged into single jobs.
- [`2026-12-10-harden-pipeline-isolation`](../openspec/changes/archive/2026-12-10-harden-pipeline-isolation/) — the scanners were then fenced: read-only mounts, `--network none` where the platform allows it, and the honest GitLab residual (no per-job network mode exists; the committed classification file records it).
- [`2026-12-10-prune-transient-artifacts`](../openspec/changes/archive/2026-12-10-prune-transient-artifacts/) — the storage simplified last: transients expire, evidence is kept, the classification is one committed file the suites enforce.

The order was deliberate: measure the speed first, then pay for isolation
where it mattered, then let the simplification follow the measurement.

## Arc 4 — The promotion's tool, and the audit findings that closed

- [`2026-12-09-switch-promotion-to-regctl`](../openspec/changes/archive/2026-12-09-switch-promotion-to-regctl/) — the promotion's skopeo pull-and-push hop was replaced by one registry-to-registry `regctl image copy` (release-pinned, digest-verified); the copy preserves the staged digest, measured.
- [`2026-12-13-close-audit-findings`](../openspec/changes/archive/2026-12-13-close-audit-findings/) — the audit's own findings were closed rather than waved: the verification key became a registry artifact retrievable after CI artifacts expire.

The arcs do not name every archived change — the scaffolding
([`2026-11-26-bootstrap-api-tooling`](../openspec/changes/archive/2026-11-26-bootstrap-api-tooling/)),
the product ([`2026-12-16-add-private-notes-api`](../openspec/changes/archive/2026-12-16-add-private-notes-api/)),
the evidence chain ([`2026-11-28-add-supply-chain-sbom-vex-signing`](../openspec/changes/archive/2026-11-28-add-supply-chain-sbom-vex-signing/),
[`2026-12-03-add-supply-chain-cbom`](../openspec/changes/archive/2026-12-03-add-supply-chain-cbom/))
and the rest of the registry stand in the
[archive](../openspec/changes/archive/) with their dates.

## Why two adapters, and why that is the point

The pipeline's deepest claim is not any single gate — it is that the gates
are _portable_. Every gate is a call to the same committed wrappers under
`ci/common/`; the provider YAML only schedules them. GitLab is the target
platform, but the GitHub adapter exists to prove the claim, not to serve a
second audience: wiring a new provider must require no change to the
scanning, the SBOM, the signing, or the promotion — the arc above is the
receipt, and the parity suites enforce it job-for-job on every commit.

Look at where the two adapters _differ_, and notice it is never in the
gates: the platform facts (run boundaries, cache semantics, network modes,
uid accommodations) live in the hosting forms and the scheduling, and each
one is measured and dated. That is the division of labor this repository
defends — judgment in one place, platform accommodation in the adapter,
hermetically tested at the boundary between them.
