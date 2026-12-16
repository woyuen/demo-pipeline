# Tasks

## 1. The docs skeleton and the README split

- [x] 1.1 Create `docs/` and move the README's operational content into
  pages by audience (commands and hooks; the two adapters and their
  contracts; pin and digest refresh procedures; local development and the
  emulation entry; the notes API's local run). Verify every moved section
  lands somewhere in `docs/` and nothing is dropped: a section-by-section
  checklist against the current 1,683-line README.
- [x] 1.2 Rewrite the README as the pitch: three headline facts, one ASCII
  pipeline diagram, links into `docs/` and the archive. Verify every
  link resolves and every factual claim on the pitch links its source;
  verify `pnpm lint` stays green.

- [x] 1.3 Add the root `LICENSE`: the canonical MIT text, copyright
  `2026 woyuen` (the GitHub handle). Verify the text matches the canonical
  MIT license verbatim and the README's pitch links the file.

## 2. The CRA evidence map

- [x] 2.1 Write `docs/cra-evidence-map.md`: the obligations-to-artifacts
  table (Annex I machine-readable SBOM, vulnerability identification,
  documented exceptions, secure development, update integrity, crypto
  agility — each mapped to the file the pipeline really produces), the
  verified dates (entry into force 2024-12-10; Article 14 reporting since
  2026-09-11; full application 2027-12-11), and the hook the repo
  already carries (the SBOM job's "both CRA-recognised formats"). Verify
  each mapped artifact names a file the workflows actually produce, and
  verify by search that no page anywhere claims compliance — the honesty
  rule with its four named limits is stated, "compliant" is not.

## 3. Phases and the decision log

- [x] 3.1 Write `docs/phases.md`: the stage -> scan -> promote ASCII flow
  and the phase -> attack answered -> evidence produced table for all
  eight phases (SAST, SCA, IaC, secrets, SBOM, VEX, signing, promotion
  audit). Verify each evidence file named in the table appears in the
  workflows' published outputs.
- [x] 3.2 Write `docs/decisions.md`: the four narrated arcs (shell -> 
  Python gates; the GitHub adapter's measured platform refusals; speed
  -> isolation -> simplification; the regctl switch and the closed audit
  findings), each linking its archived changes under
  `openspec/changes/archive/`. Verify every link resolves and no arc
  narrates a change the archive does not contain.

## 4. Watch it fail, and the quickstart

- [x] 4.1 Write `docs/watch-it-fail.md`: name each gate's deliberate bad
  sample (where the sample is committed or planted in a test) and where
  the failure evidence lives (the gate's test, the blocked-run shape).
  Verify every named sample exists in `ci/common/gates/tests/`.
- [x] 4.2 Write `docs/quickstart.md`: the pinned pnpm command surface,
  the local emulation entry, and the register -> login -> IDOR-attempt
  walkthrough against the live notes API, placeholders only. Verify every
  documented command matches the `package.json` scripts (no raw tool
  invocation anywhere) and no real credential appears.

## 5. Measured performance and the artifact inventory

- [x] 5.1 Write `docs/performance.md`: the artifact inventory table (each
  gate's produced files, formats, and where they attach) and the measured
  post-notes-api pipeline durations, every number citing its run and
  date (no estimated figures). Verify each number names a real run; a
  number without a run does not ship.

## 6. The comment passes and the open rule change

- [x] 6.1 Pass `supply-chain.yml` (225 comment lines): long narrative
  paragraphs become one-line dated pointers linking their `docs/` page;
  the facts and their measurement dates stay at their posts. Verify
  `pnpm lint` and `pnpm test:py` are green after the pass.
- [x] 6.2 Pass `analysis.yml` (165) and `ci.yml` (75): the same
  treatment. Verify `pnpm lint` and `pnpm test:py` are green after the
  pass.
- [x] 6.3 Write the convention into `AGENTS.md`: code comments are short
  dated pointers (fact + measurement date + link), platform-fight details
  appear only with their date, narratives live in `docs/`. Verify the
  stated rule matches what the passes actually produced, and the note
  that the git-history rule and the archive rule are unchanged.

## 7. The French page

- [x] 7.1 Write `docs/fr-vitrine.md`: the landing story rendered in
  French — the pitch, the CRA summary, the phases headline, the links —
  marked as a translation of the English source of truth. Verify it
  makes no claim absent from the English pages and cites them as the
  canonical source.

## 8. Integration sweep

- [x] 8.1 Run the complete pinned set and report the real output: `pnpm
  lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and
  `pnpm test:py`. Verify every command exits 0.

## Workflow follow-up

- First real run after the change (the standing measured-facts pattern):
  confirmed — the merge-request runs of 2026-12-16 (GitLab 6 min 07 s,
  GitHub 6 min 42 s, green end to end) ran the pipeline identically;
  comments and docs cost nothing functional. The numbers are recorded in
  `docs/performance.md`.
- Addition after task completion (user request, 2026-12-16): Mermaid
  diagrams added to five `docs/` pages (the needs-graph and digest sequence
  in `phases.md`, the blocked-run shape in `watch-it-fail.md`, the API
  walkthrough in `quickstart.md`, the run composition in
  `github-pipeline.md`, the arcs timeline in `decisions.md`) — rendered by
  the hosting platform per design D6, no toolchain added; the README's
  ASCII diagram stays ASCII per design D1. The lint, Python and gate suites
  re-proven green after the edit.
- Addition after task completion (user request, 2026-12-16):
  `docs/why-the-gates.md` — the eight gates explained in plain words, one
  worked attack story each, linked from the README's pitch, `phases.md` and
  `watch-it-fail.md`; no gate, evidence file, or behavior changed.
- Addition after task completion (user request, 2026-12-16): a README
  section, "What this demo deliberately leaves out" — DAST, publishing
  outside the platform registry, keyless signing, vault/rotation,
  dependency-update bots, runtime/cluster posture, product breadth, CBOM
  verdicts, compliance claims — each with the reason and its recorded
  decision point; links verified. The same table is rendered in French in
  `docs/fr-vitrine.md` (marked as a faithful translation, English pages
  canonical), and the French "reader in a hurry" bullet now mirrors the
  English one pointing at `why-the-gates.md`.
- Addition after task completion (user request, 2026-12-16): the pedagogy
  pass — `docs/glossary.md` (twenty entries, one sentence each, with the
  page that carries the concept in depth), `docs/reading-a-run.md` (what a
  green and a red run look like on both platforms, where the evidence
  lives, what a fork sees), the "why two adapters" section in
  `decisions.md`, the "What the CRA is, in three sentences" introduction on
  `cra-evidence-map.md`, the "Verifying a release yourself" consumer
  section on `phases.md` (pointing at the verification-key depth in the
  GitHub adapter page), and a French CRA summary in `fr-vitrine.md` marked
  as a summary of the canonical English page; the README depth table and
  `why-the-gates.md` link the new pages. Links and anchors verified; lint,
  Python and gate suites green.
- Addition after task completion (user request, 2026-12-16): browsing order
  and French reorganization — `docs/README.md` is the table of contents
  (three entry points by available time, the seventeen pages numbered);
  `docs/fr-vitrine.md` renamed to root `README.fr.md` (git mv, history
  preserved, internal links re-rooted); the French CRA summary moved from
  the landing page into `docs/fr/cra-evidence-map.md` (marked as a summary
  of the canonical English page) and `docs/fr/README.md` indexes the
  French renderings; the root README links the TOC and the new locations.
  Links verified across `docs/fr/`; lint, Python and gate suites green.
- Addition after task completion (user request, 2026-12-16): the legal-text
  block on both CRA pages (English canonical and French summary) — the
  act's identity, its OJ publication date and CELEX number, and the
  equally-authentic English and French EUR-Lex editions (one act, one
  text; CELEX 32024R2847 verified by search); "pour le marché local"
  removed from the French landing page's translation marker;
  `docs/repository-map.md` (the tree's who-does-what, one line per path,
  with the layout's one rule) added as TOC entry 9 and in the README depth
  table. Links verified; lint, Python and gate suites green.
- Addition after task completion (user request, 2026-12-16): the
  contributor path — CI badges (GitHub Actions + GitLab pipeline) at the
  top of the README (both remotes verified; the badges are the answer to
  the visibility question: they render publicly once the projects go
  public, and registry visibility must be flipped separately for
  third-party verification to work — recorded here for the review);
  `CONTRIBUTING.md` (setup, the rules that matter, what a fork's pull
  request runs, reporting — deliberately no disclosure policy invented,
  SECURITY.md not requested); the anti-drift documentation rule in
  `AGENTS.md` (a changed gate changes its docs page in the same commit,
  pages link their sources, French pages are renderings of the English
  canon); `README.fr.md` links its `docs/fr/` index; the repository map
  states the archive is the changelog. Links verified; lint, Python and
  gate suites green.
- Addition after task completion (user request, 2026-12-16): the badges
  relabeled — the GitHub caller workflow's `name:` is now `github` (the
  native badge displays the workflow name; no suite or reference asserts
  the old name, and the file stays `ci.yml`), the GitLab badge carries
  `key_text=gitlab` (verified against a public project's SVG); both alt
  texts renamed accordingly. Lint, Python and gate suites green.
- Addition after task completion (user request, 2026-12-16): the fidelity
  pass — the change count removed from the reader-facing pages (README,
  README.fr.md, the TOC, the repository map, the decision log title and
  intro: the count drifts with every commit; the pages now say "the dated
  changes"); the reader identity left vague on `phases.md` ("any reader",
  no recruiter anywhere in the rendered docs — the planning artifacts keep
  their record); the French rendering marker reworded from "mise en scène"
  (theatrical, no sense here) to "déclinaison" on README.fr.md and
  docs/fr/README.md — the pipeline-stage translations ("l'image est mise
  en scène") stay, being the correct French for _stage_. Lint, Python and
  gate suites green.
- Archive the change after review, confirming the comment passes kept
  the hermetic suites green throughout.
