# Tasks

## 1. Red: shellspec coverage for the secret scan scope

- [x] 1.1 Add `spec/secrets_spec.sh` (same fixture pattern as
  `spec/check_digests_spec.sh`: copy `ci/secrets.sh` and `ci/lib.sh` into a
  temporary repository root) covering the fail-closed cases: no
  `.kingfisherignore` exits non-zero and names the file; a file with only
  comments and blank lines also exits non-zero. Verify with `pnpm test:shell`:
  the two cases fail against the current script.
- [x] 1.2 Add the scope cases to the same suite: comment and blank lines are
  ignored while path entries become excludes; a fixture whose version-control
  config holds a token yields no finding; a file left in the report output
  directory is not read back; a matched string outside the excludes still exits
  200 and names the file; `--staged` applies the same excludes. Verify with
  `pnpm test:shell`: these fail (or error) until task 2.2 lands.

## 2. Green: committed ignore file and script wiring

- [x] 2.1 Add `.kingfisherignore` at the repository root with a comment
  explaining the grammar (one glob per line, `#` comments, no trailing slash,
  directory-level patterns) and the entries `.git`, `reports`, `.semgrep-cache`,
  `node_modules`, `dist`, `coverage`. Verify `git check-ignore -v` reports the
  file is tracked (not ignored) with `git status --short`.
- [x] 2.2 Make `ci/secrets.sh` build its argument list from
  `<repo root>/.kingfisherignore`, appending one `--exclude <entry>` per path
  line in both worktree and `--staged` mode, and exit non-zero with a message
  naming the file when it is missing, unreadable, or yields no entries. Verify
  with `pnpm test:shell`: the whole `spec/secrets_spec.sh` suite passes.

## 3. Refactor with the suite green

- [x] 3.1 Move the ignore-file reading into a helper in `ci/lib.sh` (for example
  `exclude_args_from FILE`) only if it removes logic from `secrets.sh` without
  adding a second caller. Verify `pnpm test:shell` still passes and
  `ci/secrets.sh` reads no exclusion pattern of its own (`grep -n exclude
  ci/secrets.sh` shows only the helper call).
  *Not needed:* `ci/sast.sh` keeps its own scope mechanism (design D1), so the
  helper would have exactly one caller — a premature abstraction the project
  context forbids. Skipped deliberately; `pnpm test:shell` stays 12/12 and
  `grep -n 'exclude' ci/secrets.sh` lists only the generated argument name.
- [x] 3.2 Document `.kingfisherignore` in `README.md` next to the gate/report
  paragraph: what it is, the grammar, which paths are excluded and why, and that
  a missing file fails the gate. Verify every command quoted in the paragraph
  runs as written.

## 4. Integration check on the real checkout

- [x] 4.1 Run `ci/secrets.sh` (no `BASELINE_COMMIT`) in this checkout and
  confirm it exits 0 with `reports/kingfisher.sarif` written and no finding for
  `.git/config`, `reports/`, or `.semgrep-cache/`.
- [x] 4.2 Plant a fixture secret outside the excluded paths (temporary file
  under `src/`, removed afterwards) and confirm `ci/secrets.sh` exits 200 and
  the report names it; confirm `git status --short` is unchanged afterwards.
- [x] 4.3 Run `pnpm lint`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and
  `pnpm test:shell` and report the actual output.

## Workflow follow-up

- Archive the change after the repository's review requirements are satisfied.
- Re-run the GitLab `secrets` job on a branch pipeline and confirm it is green
  with `reports/kingfisher.sarif` published as an artifact.
