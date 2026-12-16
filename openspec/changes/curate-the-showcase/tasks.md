# Tasks

## 1. The docs skeleton and the README split

- [ ] 1.1 Create `docs/` and move the README's operational content into
  pages by audience (commands and hooks; the two adapters and their
  contracts; pin and digest refresh procedures; local development and the
  emulation entry; the notes API's local run). Verify every moved section
  lands somewhere in `docs/` and nothing is dropped: a section-by-section
  checklist against the current 1,683-line README.
- [ ] 1.2 Rewrite the README as the pitch: three headline facts, one ASCII
  pipeline diagram, links into `docs/` and the archive. Verify every
  link resolves and every factual claim on the pitch links its source;
  verify `pnpm lint` stays green.

- [ ] 1.3 Add the root `LICENSE`: the canonical MIT text, copyright
  `2026 woyuen` (the GitHub handle). Verify the text matches the canonical
  MIT license verbatim and the README's pitch links the file.

## 2. The CRA evidence map

- [ ] 2.1 Write `docs/cra-evidence-map.md`: the obligations-to-artifacts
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

- [ ] 3.1 Write `docs/phases.md`: the stage -> scan -> promote ASCII flow
  and the phase -> attack answered -> evidence produced table for all
  eight phases (SAST, SCA, IaC, secrets, SBOM, VEX, signing, promotion
  audit). Verify each evidence file named in the table appears in the
  workflows' published outputs.
- [ ] 3.2 Write `docs/decisions.md`: the four narrated arcs (shell -> 
  Python gates; the GitHub adapter's measured platform refusals; speed
  -> isolation -> simplification; the regctl switch and the closed audit
  findings), each linking its archived changes under
  `openspec/changes/archive/`. Verify every link resolves and no arc
  narrates a change the archive does not contain.

## 4. Watch it fail, and the quickstart

- [ ] 4.1 Write `docs/watch-it-fail.md`: name each gate's deliberate bad
  sample (where the sample is committed or planted in a test) and where
  the failure evidence lives (the gate's test, the blocked-run shape).
  Verify every named sample exists in `ci/common/gates/tests/`.
- [ ] 4.2 Write `docs/quickstart.md`: the pinned pnpm command surface,
  the local emulation entry, and the register -> login -> IDOR-attempt
  walkthrough against the live notes API, placeholders only. Verify every
  documented command matches the `package.json` scripts (no raw tool
  invocation anywhere) and no real credential appears.

## 5. Measured performance and the artifact inventory

- [ ] 5.1 Write `docs/performance.md`: the artifact inventory table (each
  gate's produced files, formats, and where they attach) and the measured
  post-notes-api pipeline durations, every number citing its run and
  date (no estimated figures). Verify each number names a real run; a
  number without a run does not ship.

## 6. The comment passes and the open rule change

- [ ] 6.1 Pass `supply-chain.yml` (225 comment lines): long narrative
  paragraphs become one-line dated pointers linking their `docs/` page;
  the facts and their measurement dates stay at their posts. Verify
  `pnpm lint` and `pnpm test:py` are green after the pass.
- [ ] 6.2 Pass `analysis.yml` (165) and `ci.yml` (75): the same
  treatment. Verify `pnpm lint` and `pnpm test:py` are green after the
  pass.
- [ ] 6.3 Write the convention into `AGENTS.md`: code comments are short
  dated pointers (fact + measurement date + link), platform-fight details
  appear only with their date, narratives live in `docs/`. Verify the
  stated rule matches what the passes actually produced, and the note
  that the git-history rule and the archive rule are unchanged.

## 7. The French page

- [ ] 7.1 Write `docs/fr-vitrine.md`: the landing story rendered in
  French — the pitch, the CRA summary, the phases headline, the links —
  marked as a translation of the English source of truth. Verify it
  makes no claim absent from the English pages and cites them as the
  canonical source.

## 8. Integration sweep

- [ ] 8.1 Run the complete pinned set and report the real output: `pnpm
  lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and
  `pnpm test:py`. Verify every command exits 0.

## Workflow follow-up

- First real run after the change (the standing measured-facts pattern):
  confirm the pipeline runs identically — comments and docs cost nothing
  functional.
- Archive the change after review, confirming the comment passes kept
  the hermetic suites green throughout.
