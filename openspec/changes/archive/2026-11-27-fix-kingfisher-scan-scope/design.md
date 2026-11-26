# Design

## Context

See proposal.md — Why.

`ci/secrets.sh` today invokes one command:

```sh
set -- scan . --no-validate --format sarif --output reports/kingfisher.sarif
# then optionally: --staged, --since-commit "$BASELINE_COMMIT"
```

`--output` is always `reports/kingfisher.sarif`, written before the scan
finishes, and the scan root is always `.`. Kingfisher 2.6.0 accepts a repeatable
`--exclude <PATTERN>` (glob on the path). Observed on a probe repository built
under `/tmp/opencode`:

- `.gitignore` is **not** consulted: appending `reports/` and `.semgrep-cache/`
  to `.gitignore` left the finding count unchanged.
- A trailing slash in the pattern does not match: `--exclude 'reports/'` still
  scanned `reports/`, while `--exclude 'reports'` matched.
- The exclusion must name the directory, not its contents:
  `--exclude '.git'` matched, `--exclude '.git/*'` did not.
- A repository whose `.git/config` holds a `gitlab-ci-token` clone credential
  yields exactly one `generic-credential-uri` finding that disappears with
  `--exclude '.git'`.
- The probe scan of this repository, unfiltered, reported 36 findings: own SARIF
  output (4), semgrep-rules secret fixtures under `.semgrep-cache/` (~30), and
  scratch data under `reports/`. With `--exclude 'reports' --exclude
  '.semgrep-cache'` it reported 0.

Semgrep keeps its own scope mechanism (`.semgrepignore` plus the `*.md` exclude
in `ci/sast.sh`); this change does not share one exclusions file between gates.

## Goals / Non-Goals

**Goals:**

- One reviewable, committed file that owns the secret scan's excluded paths, so
  local hooks and the GitLab job scan the same scope.
- A script that holds no exclusion pattern of its own and cannot fall back to
  scanning the whole checkout.
- Hermetic shellspec coverage of the scope, including the failure modes.

**Non-Goals:**

- No new Kingfisher rule, severity, confidence, or `SECRETS_BLOCKING` behavior.
- No change to the exit-code contract (0 clean, 200 findings, other = error) or
  to the fail-closed rules already in the script.
- No unified exclusions format across Kingfisher and Semgrep.
- No change to `.gitignore`, `.semgrepignore`, the job definition, or the pinned
  image.

## Decisions

### D1. A dedicated `.kingfisherignore` at the repository root, not flags in the script

The excluded paths are scanner policy, not gate logic: they must be reviewable
on their own and editable without reading shell. The root location matches the
siblings that already exist (`.gitignore`, `.dockerignore`, `.semgrepignore`) and
is where Kingfisher's scan root is.

*Alternative rejected:* repeated `--exclude` flags in `ci/secrets.sh` — every new
excluded path becomes a script change, and the file stays invisible in review.
*Alternative rejected:* reusing `.gitignore` — the Git ignore list is a different
contract (it also drives `git status`, lefthook's staged-file list, and
`.dockerignore` decisions), and Kingfisher does not read it anyway.

### D2. File grammar: one glob per line, `#` comments, blank lines skipped

The script reads the file, strips blank lines and `#` lines, and appends
`--exclude <entry>` in file order. This mirrors `.semgrepignore` / `.gitignore`
grammar closely enough to need no documentation beyond one README paragraph, and
keeps the parsing to a POSIX `read` loop — no `xargs`, no `eval`, no quoting
tricks.

*Alternative rejected:* a `ci/kingfisher-ignore.env` with a space-separated
`KINGFISHER_EXCLUDE` variable — closer to `ci/tool-images.env`, but the name
would have to say "env" while the content is an ignore list, and a path with a
space would need quoting rules the shell would then have to parse.

### D3. Initial content excludes generated and tooling paths only

```
# (comment explaining each group)
.git
reports
.semgrep-cache
node_modules
dist
coverage
```

`.git` is written by the platform (clone credential) or the user. `reports` is
the gate's own output (`--output reports/kingfisher.sarif`), `dist` and
`coverage` are build products, `node_modules` is a dependency tree, and
`.semgrep-cache` holds downloaded semgrep-rules fixtures that contain rules'
example tokens by construction. None of them is authored source, so excluding
them is scope definition, not suppression.

Entries are bare paths without a trailing slash, per the observed Kingfisher
matching rules. The comment above the list records that constraint so a future
editor does not reintroduce `foo/` and silently widen the scope.

### D4. Missing or empty ignore file fails closed

The script resolves the file relative to the repository root (so a hook running
from a subdirectory behaves identically), and exits non-zero with a message
naming `<root>/.kingfisherignore` when it is absent, unreadable, or yields zero
entries. A gate that cannot prove its scope must not report clean.

*Alternative rejected:* defaulting to no excludes with a warning — silently
restores the red pipeline and the false negatives that switching to a file
avoids; violates "hooks must never hide a failing check" in the other direction.

### D5. `--staged` applies the same excludes

Both modes build their argument list from the same file. Kingfisher's staged mode
synthesizes a commit from the index, so `.git` is irrelevant there, but the index
can still contain a file under `reports/` or `.semgrep-cache/` (the directories
are gitignored, yet `git add -f` exists), and one scope is simpler to reason
about and to test than two. The spec scenario "Staged scan uses the same
excludes" pins this.

### D6. Testing at the script boundary with shellspec

`spec/secrets_spec.sh` follows the existing `spec/check_digests_spec.sh` pattern:
build a fixture directory per example, copy `ci/secrets.sh` with its `ci/lib.sh`
dependency into it (the script `cd`s to its own parent, so a fixture root must
contain a working `ci/`), and run the gate against the fixture. The Kingfisher
binary is provisioned by mise like the other specs; the cases do not need it for
the fail-closed ones and use real pattern files (no network) for the scan ones.

Cases map one-to-one to the spec scenarios: comments/blank lines parse, excluded
paths yield no findings, a report directory is not rescanned, a real secret
outside the excludes still exits 200, missing file fails closed, empty file fails
closed, and staged mode honors the same excludes.

## Risks / Trade-offs

- [Kingfisher's `--exclude` matching is version-specific (no trailing slash,
  directory-level)] → the `.kingfisherignore` comment records the rule, and
  `spec/secrets_spec.sh` fails if a bumped Kingfisher changes matching.
- [A path hidden under an excluded directory is never scanned] → the excluded
  names are fixed and reviewed; adding one is a visible diff. Excluded are
  generated paths only, and `.env*`-style secrets in source stay in scope.
- [Gates diverge: Semgrep uses `.semgrepignore`, Kingfisher uses
  `.kingfisherignore`] → accepted deliberately: each scanner's grammar is
  native and documented next to the gate; neither file pretends to cover the
  other.
- [Fail-closed on a missing file breaks an environment that deploys the script
  alone] → the GitLab module ships the whole checked-out repository, and
  `lefthook.yml` runs from the repo root, so the file is always present where
  the gate runs.

## Migration Plan

1. Add `spec/secrets_spec.sh` (red against the current script).
2. Add `.kingfisherignore` and the reading logic in `ci/secrets.sh`; suite green.
3. Extract the argument-building into a small `ci/lib.sh` helper if it keeps
   `secrets.sh` simpler (refactor step, suite stays green).
4. Update `README.md` next to the report/gate paragraph.
5. Observe locally: `ci/secrets.sh` must pass in this checkout, and a secret
   planted outside the excludes must still fail.

Rollback: revert the commit — the previous script scanned `.` without excludes
and no artifact or job change depends on the file.
