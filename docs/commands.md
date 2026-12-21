# Commands and hooks

## Commands

The only supported interface is the pnpm scripts below. Documentation, hooks,
and CI call these scripts — never the underlying tools directly.

| Command           | Behavior                                                  |
| ----------------- | --------------------------------------------------------- |
| `pnpm lint`       | Biome check: format verification plus lint rules          |
| `pnpm typecheck`  | TypeScript strict check; emits nothing                    |
| `pnpm test`       | Vitest run; hermetic (offline, in-process, no listener)   |
| `pnpm test:py`    | pytest run over `ci/common/gates/tests/` (the gate logic) |
| `pnpm build`      | Compiles the production artifact into `dist/`             |
| `pnpm start`      | Development watch server running the TypeScript sources   |
| `pnpm serve`      | Runs the built artifact (`node dist/server.js`)           |
| `pnpm db:migrate` | Applies the ordered SQL migrations to `$DATABASE_PATH`    |

`pnpm format` writes formatting instead of only checking it.

## Git hooks (lefthook)

Commits and pushes are gated by lefthook. `lefthook.yml` composes the checks
and runs them **in parallel**, so the gate takes as long as its slowest check
and every check streams its own progress and result. Install the hooks once
per clone:

```sh
pnpm hooks:install
```

- `pre-commit` (every commit), in parallel: `pnpm lint`, `pnpm lint:py`
  (ruff over the gate logic), `pnpm typecheck`,
  the secret scan over the exact staged content
  (`python3 ci/common/gates/local.py secrets --staged`),
  the static analysis over the staged files
  (`python3 ci/common/gates/local.py sast {staged_files}`),
  and — when a `*gitlab-ci*.yml` or a `.github/workflows/*.yml` file is
  staged — its adapter schema check (the same pinned `check-jsonschema`:
  `vendor.gitlab-ci` for GitLab, the vendored `vendor.github-workflows`
  builtin for GitHub). The two scans run
  through the committed local gate entry, which chains the same preparation,
  tool, and verdict the pipeline jobs run.
- `pre-push` (every push), in parallel: the same checks diff-aware plus
  `pnpm test`. Both gates receive `BASELINE_COMMIT`, resolved locally by
  `ci/common/wrappers/baseline-commit.sh` (merge-base of `origin/main` and `HEAD`) — the
  baseline that CI platforms provide for free (e.g. GitLab's
  `CI_MERGE_REQUEST_DIFF_BASE_SHA` on MR pipelines) but a local clone does
  not. Findings are then reported only on changed code; when no baseline
  resolves, the gates scan everything instead: full git history for secrets,
  whole tree for static analysis.
- Legacy adoption is the diff scan's job: with `BASELINE_COMMIT` set, old
  code passes and only findings on changed code block — no extra option
  needed.
- Blocking policy: one rule set, one scan; what is reported blocks by
  default. `SAST_BLOCKING=false` / `SECRETS_BLOCKING=false` go one step
  further and record findings without failing (observe-only — e.g. the first
  days of an adoption, or dashboards). Set them per context (inline in the
  `lefthook.yml` run line, or the CI job environment). This repository keeps
  the defaults (blocking).
- The gates are contract-driven: a Python preparation (stdlib only, on
  `PYTHON_IMAGE`) validates every input, computes every tool option, and
  writes a dotenv contract carrying the **complete tool argv** — every flag,
  threshold, target, and output path, with the policy defaults (blocking
  severities, skip directories) computed there and nowhere else; an input
  that cannot be encoded as a single argument (an ignore-file entry or scan
  target containing whitespace) fails the preparation. The tool executes
  through a one-line wrapper under `ci/common/wrappers/` that holds **no validation of its
  own**: it word-splits the computed argv (with `set -f`, since argv values
  carry glob tokens), runs the tool, maps the exit code, and records
  evidence. Pipelines call the same wrappers byte-for-byte. GitLab:
  `image: $SEMGREP_IMAGE` and `script: ci/common/wrappers/run-sast.sh`, with the baseline
  arriving as a declared adapter variable (`BASELINE_COMMIT:
  $CI_MERGE_REQUEST_DIFF_BASE_SHA` on the preparation job); GitHub: the
  same scan, whose `reports/semgrep.sarif` travels as the named artifact
  `semgrep-sarif`.
- Reports: `reports/kingfisher.sarif`, `reports/semgrep.sarif` (gitignored) —
  the same files CI uploads as artifacts.
- Scan scope: the secret scan skips the paths listed in the committed
  `.kingfisherignore` at the repository root — one glob per line, `#` comments
  and blank lines ignored. Write a bare path without a trailing slash
  (`reports`, not `reports/`); Kingfisher matches whole path components and
  never reads `.gitignore`. The file is the only source of the scan scope, and
  a missing or empty file fails the gate instead of scanning the whole
  checkout, so a credential the environment writes (the CI runner's clone
  credential in `.git/config`) never blocks a pipeline.
- Never bypass the gate: `--no-verify` and skipping a scan are not acceptable
  ways to get green. Fix the cause.

The scanners are local binaries pinned through `mise.toml` (`semgrep`,
`kingfisher`, `check-jsonschema`) — run `mise install` after
cloning. The secret scanner makes no
outbound call (live validation disabled); the Semgrep rules are downloaded
once from the official semgrep-rules repository at the revision recorded in
`ci/common/semgrep/semgrep-rules.list`, verified against the committed
tarball digest the same file records (`SEMGREP_RULES_SHA256`), and cached in
`ci/cache/semgrep-cache/` (shared with CI;
the cache entry is keyed on the committed rules configuration). The rule
set is built by the committed
Python gate module (`ci/common/gates/semgrep_rules.py`, behind the thin
`ci/common/semgrep/semgrep-rules.sh` wrapper) on the pinned local tooling alone — the
mise interpreter and the virtualenv's pinned dependencies — never an ad-hoc
install. Container images are CI-only.
