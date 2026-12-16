# Proposal

## Why

The repository demonstrates a disciplined, measured, fail-closed supply
chain — and none of it is readable at the speed of its audience. A
recruiter or hiring manager lands on a 1,683-line operational README, 465
comment lines narrating decisions in place, and 25 archived changes with no
guided story, and the one question that decides whether they keep reading
(why does all this complexity exist?) has no answer on the surface. The
missing frame is timely: the EU Cyber Resilience Act's Article 14 reporting
obligations have applied since 11 September 2026 and full application
arrives 11 December 2027 — twelve months out — and this pipeline already
produces the evidence the regulation calls for; nothing in the repository
says so.

## What Changes

- **README becomes the pitch**: three headline facts, one pipeline diagram,
  links into the depth. The operational manual (commands, hooks, adapters,
  refresh procedures, local emulation — 1,683 lines, grown by the notes-api
  change) moves into `docs/` pages that keep serving maintainers.
- **`docs/` created**, the curated showcase:
  - the CRA evidence map: each pipeline artifact mapped to the obligation
    it evidences (Annex I machine-readable SBOM <- Syft's dual formats;
    vulnerability identification <- Grype; documented exceptions <- the
    committed OpenVEX; secure development <- the fail-closed gates; update
    integrity <- Cosign attestations and the digest-equality promotion;
    crypto agility <- the CBOM and the application's configurable hashing) —
    with verified dates and the honesty rule: *aligned / produces the
    evidence*, never "compliant", with the named limits (no support period
    declared, no disclosure policy, no Article 14 workflow, no conformity
    assessment);
  - phases explained: one table, each phase answering a named attack and
    naming the evidence file it produces (recruiters will not know why the
    complexity exists; the table is the answer);
  - the decision log: four narrated arcs (shell -> Python gates; the
    GitHub adapter's measured platform refusals; speed -> isolation ->
    simplification; the regctl switch and the closed audit findings), each
    linked to its archived changes — 25 dated changes turned from a flat
    directory into demonstrated judgment;
  - "watch it fail": the deliberate bad samples each gate was proven
    against, with where the failure evidence lives;
  - "verify in 5 minutes": the quickstart through the pinned pnpm scripts
    and the local emulation entry, plus the register/login/IDOR-attempt
    walkthrough of the live notes API, placeholders only;
  - tool decisions as rejected alternatives with their measurements (Cosign
    keyless out — the registry token endpoint is HTTP Basic only;
    alpine + committed-digest installers over official tool images; regctl
    for the promotion; Taskfile rejected — the pinned pnpm command surface
    is the single entry, and its caching would skip gates);
  - measured performance and the artifact inventory, every number citing
    its run and date.
- **Comment consolidation**: the workflow files' long narratives (465
  comment lines across 201/423/778-line files) become short dated pointers
  — one line stating the fact with its measurement date, linking to the
  docs narrative. The facts stay in place; the stories move where they are
  readable.
- **AGENTS.md comment-policy update**: the dated-pointer convention becomes
  the stated rule, made openly in this change, so future comments follow it
  instead of regrowing the old style.
- **One French page**: a rendering of the landing story for the local
  market. English stays canonical (the working language and the
  regulation's documentation); one substance, two renderings, no full
  mirror.
- **The MIT license**: the root `LICENSE` with the canonical text,
  copyright the GitHub handle. Without a license the legal default is all
  rights reserved — nobody, a recruiter included, may clone or run the
  repository, which contradicts the quickstart's own invitation; the
  repository then also practices the license transparency its own SBOMs
  catalog.
- Nothing functional moves: no product or pipeline behavior, no gate, no
  script, no version pin. No security tool is introduced — the tools the
  pages document are the existing ones, and every page names the artifact
  each already produces. No public API route is touched (nothing
  BREAKING).

## Capabilities

None — `skip_specs: true` (recorded in `.openspec.yaml`). The change is
documentation and comment style: the same pipeline runs, the same routes
serve, the same gates block. The specs describe observable behavior; none
changes, so no delta is invented.

### New Capabilities

- None.

### Modified Capabilities

- None.

## Impact

- Documentation surface: `README.md` (split), `docs/` (new pages), the
  French page, comment lines in `.github/workflows/*.yml`, one
  comment-convention passage in `AGENTS.md`, and the root `LICENSE`.
- Enforcement surface untouched but watched: the hermetic suites
  (`pnpm test:py`) must stay green through every comment pass — comments
  may move, nothing the suites assert may; the full pinned sweep runs in
  this change's own tasks.
- `openspec/changes/archive/` is linked, never edited; git history is never
  rewritten (the registry's immutable `<commit SHA>` tags anchor the
  evidence chain to those commits — provenance is the product).

Out of scope: any behavior change to the product or the pipeline; any
orchestrator introduction (Taskfile, settled against in the exploration);
history rewriting; archive trimming; compliance claims of any kind;
unmeasured numbers (a number without a run and date does not ship); and
the front-page exclusions the design records — raw platform
accommodations, internal design numbering, and the meta-machinery never
appear on the landing page, only in the depth with their dates.
