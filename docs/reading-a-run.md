# Reading a real run

The diagrams in [phases.md](phases.md) show the pipeline's structure; this
page shows what you actually _see_ when you open a run on either platform —
green first, then red. The job-for-job parity the wiring suites enforce
means both providers show the same story with different chrome.

## A green run

1. **It starts wide.** On push, everything with no input dependency starts
   at once: the source gates (SAST, secrets, IaC), the lint/build/test
   jobs, the digest guard — and, simultaneously, the image build and the
   database prefetch. The image chain _overlaps_ the analysis gates; it
   does not wait for them. This is the measured speed decision
   ([performance.md](performance.md)): the critical path is
   `max(cheap gates, docker-build) → sbom → vex → sign → promote`.
2. **Preparations precede their scanners.** Wherever you see a `*-prepare`
   job, its only output is the gate's contract — the validated inputs and
   the complete tool arguments — consumed by the scanner job next to it.
   A red `sast-prepare` with a green `sast` never happens: the scanner
   never starts without its contract.
3. **The image chain is the spine.** `docker-build` pushes the image under
   the `staging` tag and records the digest the registry retained; the SBOM
   catalogue, the image CBOM pass and the VEX matcher then all address that
   digest — you will never see a scanner job pull a tag.
4. **The promotion is last, and alone.** After every evidence job passed,
   `docker-promote` downloads the whole evidence set, audits it, copies the
   digest to the `<commit SHA>` tag, and re-reads what the registry
   retained. The published tag appearing is the run's verdict: everything
   before it was necessary, nothing after it exists.

## A red run

1. **The failing gate is red; everything downstream is skipped, not
   failed.** Skipped (grey) means "never started" — the `needs:` edges made
   it unreachable. A skipped promotion is the designed outcome, not an
   error: no `<commit SHA>` tag is created.
2. **The evidence that exists stays visible.** Evidence artifacts upload
   `when: always()`, so a red gate's own report is in the run's artifacts —
   the failure is auditable, not just visible. Handoff contracts keep the
   one-day retention floor.
3. **Read the failure's last lines.** Preparations fail closed _naming the
   missing input_ — a contract, a digest, a database — so the diagnosis is
   in the log, not in a rerun.
4. **One platform difference to expect** (measured, documented in
   [github-pipeline.md](github-pipeline.md)): GitLab cancels the whole
   pipeline the moment a gate fails (`workflow: auto_cancel`); GitHub has
   no run-wide fail-fast, so a condemned run's _independent_ jobs keep
   going to conclusion while the promotion skips. Same verdict, different
   burn-down.

## Where the evidence lives after the run

Every gate's report is a named artifact — the complete inventory (files,
formats, retention classes, which job uploads what) is the table in
[performance.md](performance.md). Two things outlive the run itself:

- **The published image**, under its `<commit SHA>` tag, in the project
  registry — with the verification key pushed beside it, so a third party
  can verify the attestations after the CI artifacts expire
  ([verifying a release](phases.md#verifying-a-release-yourself)).
- **The failure samples** — every gate's deliberate bad sample and the test
  that proves it fails closed lives in
  [watch-it-fail.md](watch-it-fail.md).

## What a fork sees

A fork's pull request runs the same checks with a read-only token: the
analysis cluster runs and publishes its evidence normally, the registry
writes fail closed (a red `docker-build` is the documented consequence),
and the promotion never starts. The security gates are proven on the
contribution itself, before anyone merges it.
