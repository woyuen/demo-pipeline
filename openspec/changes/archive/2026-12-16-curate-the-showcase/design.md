# Design

## Context

See `proposal.md` — Why, for the motivation. The state that shapes this
design:

- The product and pipeline are complete and archived: the notes API lives
  in `src/routes/`, its three commits (plan, implementation, archive) are
  in main, and the workflow files are exactly as the last archived changes
  left them: `ci.yml` 201 lines (75 comments), `analysis.yml` 423 (165),
  `supply-chain.yml` 778 (225) — 465 comment lines total. The README is
  1,683 lines after the notes-api change's local-run section. No `docs/`
  exists. These are the fresh, post-notes-api numbers every page cites.
- The enforcement surface is hermetic and fast: `pnpm test:py` runs the
  wiring suites, the gate tests, and the layout guards; `pnpm lint` covers
  the tree. A comment may move a narrative, but nothing the suites assert
  lives inside a comment — and every consolidation pass re-proves it.
- Nothing this change touches carries a pin: no image digest, no
  ruleset revision, no tool version. The single shared digest source
  (`ci/common/tools/tool-images.env`), the local/CI Semgrep and Kingfisher
  digest sharing, and the OIDC facts are untouched; no provider adapter
  boundary moves — the adapter YAML files stay exactly where they are,
  only their comment prose changes.
- The scope, the CRA dates, and the exclusions were settled in the
  exploration session and recorded in its replay memo; this design turns
  that record into decisions. The earlier `fold-adapter-boilerplate` change
  was captured and abandoned (readability work that fought the wiring
  suites), so the fetch census stands: 38 by-name fetch steps.

## Goals / Non-Goals

**Goals:**

- A reader spends ten seconds on the README and knows what this is; two
  minutes in `docs/` and knows why it is built this way; and a diligent
  reader can verify every claim in the depth (the archive, the runs, the
  tests).
- Every shipped number cites its measured run and date — the repository's
  own convention applied to its documentation.
- The hermetic suites green through every pass: the showcase cannot cost a
  gate.

**Non-Goals:**

- No behavior change of any kind — no product route, no pipeline gate, no
  script, no pin, no orchestrator (Taskfile was settled against in the
  exploration: the pinned pnpm command surface is the single entry).
- No history rewrite, no archive edit: `openspec/changes/archive/` is
  linked from the depth, never trimmed — the 25 dated changes are the
  process proof.
- No compliance claim, ever — the CRA page says "aligned / produces the
  evidence" and names the limits it does not reach.

## Decisions

**D1 — The four layers.**
README (pitch: three headline facts, one diagram) -> `docs/` (the curated
depth) -> the archive (linked proof, narrated) -> the source comments
(one-line dated pointers). Nothing is deleted; everything is re-homed to
the layer where its audience reads. The current README is the
maintainers' manual and becomes `docs/` operations pages wholesale — the
split is by audience, not by rewrite.

**D2 — The CRA evidence map is the orientation page.**
Dates verified 2026-12-16: Regulation (EU) 2024/2847 entered into force
10 December 2024; Article 14 reporting obligations apply since 11 September
2026 (the ENISA Single Reporting Platform is operational); full
application is 11 December 2027. The page maps obligations to artifacts
the pipeline already produces — Annex I machine-readable SBOM (Syft's
SPDX + CycloneDX, digest-linked; the workflow file already documents
"both CRA-recognised formats"), vulnerability identification (Grype,
CRITICAL/HIGH blocking), documented exceptions (the committed OpenVEX),
secure development (the fail-closed gate chain), update integrity (Cosign
attestations, the digest-equality promotion), crypto agility (the CBOM plus
the application's configurable hashing). The honesty rule is part of the
design, not a footnote: *aligned, never compliant*, with the four named
limits (no support period declared, no disclosure policy, no Article 14
workflow, no conformity assessment) — a bounded claim reads senior; an
inflated one is a red flag to any reader who knows the regulation.

**D3 — One substance, two renderings.**
English is canonical — the repository's working language, and a European
regulation is documented once. The French page renders the landing story
(the pitch, the CRA map's summary, the phases table's headline, the links)
for the local market; it is marked as a translation and carries no claim
absent from the English pages. Rejected: a full bilingual mirror — mirrors
drift, and the drift always lands in the reader's language.

**D4 — The comment convention, changed openly.**
Workflow comments become one line stating the fact with its measurement
date, linking to the docs narrative — the fact stays at its post, the
story moves to where it reads. Raw platform accommodations (the open
mounts, the unconfined security options, the runtime-library dances)
appear only with their measurement date, in the depth pages, never on the
front page. The convention itself is written into `AGENTS.md` inside this
change so future comments follow it instead of regrowing the old style.
Rejected: deleting the comments outright — the measured facts are load
-bearing documentation; only the narratives are redundant with `docs/`.

**D5 — The exclusions are a decision, not an oversight.**
The front page never carries: raw accommodations without their dates,
internal design numbering (the D1..D10 shorthand becomes the four narrated
arcs), the meta-machinery (the governance/allowlist gates, the wiring
suites, the local emulation — depth links only), or the operational
manual. Never, anywhere: compliance claims, unmeasured numbers,
realistic-looking secrets (placeholders only — an existing repo rule this
change applies to itself).

**D6 — Verification is the repository's own, nothing new.**
No documentation toolchain: plain markdown under `docs/`, rendered by the
hosting platform — a site generator (mdBook, Docusaurus) is rejected as a
toolchain added to a repository whose thesis is minimal moving parts. The
checks this change runs are the ones the repo already owns: `pnpm lint`
and `pnpm test:py` after every comment pass (the suites prove nothing
asserted moved), link resolution for every docs page, content-vs-source
tracing (every CRA-mapped artifact names a file the pipeline really
produces; every decision-log arc links into the archive; every
watch-it-fail sample names a test that exists), and the full pinned sweep
at the end.

**D7 — The MIT license, held by the GitHub handle.**
Without a license file the legal default is all rights reserved: nobody —
a recruiter included — may clone, run, or modify the repository, which
contradicts the quickstart's invitation and the showcase's transparency
thesis. MIT is the recognized, one-page standard; the copyright line
carries the GitHub handle (`2026 woyuen`). The choice closes the loop the
pipeline itself draws: the Syft SBOMs inventory every dependency's
license, and the repository's own license extends the same transparency.
Rejected: 0BSD/Unlicense (zero attribution, less conventional);
Apache-2.0 (the patent grant is enterprise weight a demo does not carry);
no license (the default that forbids the demo's own quickstart).

## Risks / Trade-offs

- [A comment pass could clip a line the suites or the adapters rely on]
  → every pass re-runs `pnpm test:py`; the rule stated for the passes:
  facts and dates stay in place, only narrative paragraphs move.
- [Docs drift from reality as the repo evolves] → the pages link their
  sources (the workflows, the tests, the archive entries) rather than
  restating them; numbers ship only with a run and date; the French page
  is a rendering, marked as such.
- [The pitch oversimplifies] → accepted by design: the pitch's job is the
  three facts and the door into the depth; every simplification links its
  exact source.
- [Two languages to maintain] → bounded to one page: the depth is
  English-only, the French page renders the landing story, and its
  translation marker names the English source of truth.

## Migration Plan

One change, applied in passes: the docs pages land first (the comment
pointers need targets), then the comment passes, then the AGENTS.md
convention, then the French page, then the sweep. Rollback is revert —
nothing moves but markdown. The first real run after the change confirms
nothing functional moved, per the standing measured-facts pattern.

## Test Plan — why each verification lives where it does

- This change has no product or gate code, so it adds no new test level;
  its verifications are the existing hermetic suites (`pnpm test:py`
  after each comment pass — the only edits near asserted territory are
  the comment lines themselves) and structural checks that are tasks by
  nature: link resolution, source tracing, the no-compliance-claim scan.
- The sweep (`pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`,
  `pnpm build`, `pnpm test:py`) runs with real output reported, proving
  the showcase cost nothing anywhere in the pyramid.

## Open Questions

None — the scope was settled in the exploration session; the only
unknowns left are data the tasks collect (post-notes-api run durations,
watch-it-fail evidence locations), not decisions.
