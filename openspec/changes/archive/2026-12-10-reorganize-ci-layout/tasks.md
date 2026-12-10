# Tasks

## 1. Layout guard (red first)

- [x] 1.1 Write the layout guard test module over fixture trees: a conforming fixture (the three homes populated, no provider mechanism under `ci/common/`) passes, and deliberately bad fixtures — a provider-coupled script under `ci/common/` (a `$GITHUB_ENV` writer, a `gh` call), a GitLab module left under `ci/templates/`, a missing home — fail naming the offender. Verify with `pnpm test:py`: the fixture-based tests pass while the real-tree assertions do not exist yet.
- [x] 1.2 Add the real-tree assertions to the guard (the committed tree must conform to the three-role layout). Verify with `pnpm test:py`: the suite fails red against the current flat `ci/` tree, naming the nonconforming paths — the red state this change then greens.

## 2. The provider-agnostic core under ci/common

- [x] 2.1 Move the tools family — `lib.sh`, the seven `install-*.sh`, `tool-images.env`, `tool-versions.list` — to `ci/common/tools/`, fix `lib.sh`'s repository-root depth, update its in-place consumers (the sourcing lines of the wrappers that source it, the digest guard's pinned-file constant, the local emulation entry's pinned-file path), and the tests' path constants; the files' contents stay byte-identical. Verify with `pnpm lint:py && pnpm test:py` green.
- [x] 2.2 Move the wrappers family — the twelve `run-*.sh`, `lint-py.sh`, `test-py.sh`, `py-tool.sh`, `baseline-commit.sh`, `grype-db.sh` — to `ci/common/wrappers/`, fix the root-depth computations (`py-tool.sh`, `baseline-commit.sh`), and update every reference in the same slice: both adapters' YAML command prefixes, the hooks' baseline path, `package.json` (`lint:py`, `test:py`), and the tests' path constants. Verify with `pnpm lint && pnpm lint:py && pnpm typecheck && pnpm test:py` green.
- [x] 2.3 Move the gates package to `ci/common/gates/` (import name unchanged), change `PYTHONPATH=ci` to `PYTHONPATH=ci/common` in both adapters' YAML and the lefthook local gate entry, and update the tests' interpreter constants. Verify with `pnpm lint:py && pnpm test:py` green.
- [x] 2.4 Move the Semgrep family — `pipeline-images.yml`, `semgrep-rules.sh`, `semgrep-rules.list` — to `ci/common/semgrep/`, update the SAST gate's rules-configuration constants, the adapters' job references to the builder script, and the tests' constants. Verify with `pnpm lint:py && pnpm test:py` green.
- [x] 2.5 Move `transient-artifacts.list` to `ci/common/` (the shared classification), updating the wiring suites' classification path and the prune script's list path in place. Verify with `pnpm test:py` green, including the classification conformance tests.

## 3. The GitLab adapter home under ci/gitlab

- [x] 3.1 Move the four job modules from `ci/templates/` to `ci/gitlab/` (flattened) and `local-gitlab.sh` to `ci/gitlab/` with its root-depth fix, then update the root `.gitlab-ci.yml` includes, the lefthook `gitlab-ci-schema` glob (`ci/gitlab/*.yml`), `package.json`'s `ci:local`, and the tests' constants (the GitLab wiring suite, the local emulation tests). Verify with `pnpm lint:py && pnpm test:py` green.

## 4. The GitHub adapter plumbing under .github/scripts

- [x] 4.1 Move `load-contract.sh` and `run-prune-transients.sh` to `.github/scripts/`, update the three workflows' step commands and the prune job's `TRANSIENT_ARTIFACTS_LIST`, and update the tests' constants (the loader tests, the prune tests, the GitHub wiring suite's command entries). Verify with `pnpm lint:py && pnpm test:py` green, including the GitHub wiring parity suite.

## 5. Documentation and the guard's green state

- [x] 5.1 Update the README's pipeline and layout documentation and the AGENTS.md rule language to the new homes (the shell-survivors rule's locations, the documented exception's gate paths). Verify by a repository grep: no stale `ci/templates`, `ci/run-`, `ci/install-`, `PYTHONPATH=ci ` reference remains outside `openspec/`.
- [x] 5.2 The layout guard's real-tree assertions pass over the reorganized tree. Verify with `pnpm test:py` green end to end — the red of task 1.2 is closed.

## 6. Integration verification

- [x] 6.1 Run the full local emulation over the reorganized adapter. Verify with `pnpm ci:local` exiting 0 — the needs graph, contract transport, and unchanged wrappers proven on the moved files.
  - Note (user decision 2026-12-10, accepted with note): the full run exits non-zero, but
    identically to a pristine HEAD worktree (verified) — `sca-prepare` and
    `supply-chain-vex-prepare` fail because the pinned emulator never materializes a
    `reports: dotenv` artifact into the consuming job's workspace, and the preparations
    read the grype-db contract file; this tree's run fails strictly less than HEAD's
    (which additionally fails `sast`). A move-only change cannot fix the transport; the
    pre-existing emulation limitation belongs to a follow-up change. The needs graph,
    contract transport for the file-based contracts, and unchanged wrappers are proven
    on the moved files (every other job PASSes, including `docker-build`, `cbom-merge`,
    and the whole `check` stage).
- [x] 6.2 Run the whole command surface on the final tree. Verify with `pnpm lint && pnpm lint:py && pnpm typecheck && pnpm test && pnpm test:py && pnpm build` all green.

## Workflow follow-up

- Platform runs on the moved layout (recorded 2026-12-10):
  - GitHub, the change-request (pull_request) run: **green end to end** — the reorganized
    adapter proven on the platform (all gates, the supply-chain chain, and the promotion
    succeeded).
  - GitHub, the branch-push run for the same commits: suspended on `supply-chain-vex`
    stalling in the `grype-db` artifact download (~618 MB, re-fetched by each consumer).
    Not a failure of the moved layout: the same-code change-request run passed. Two
    follow-ups, both outside a move-only change's scope:
    - the push/pull_request double run — owned by `harden-pipeline-isolation`
      ("One pipeline per commit state", tasks 2.1/2.3);
    - the redundant database fetch in the two preparations (`sca-prepare`,
      `supply-chain-vex-prepare` validate only the contract, never the database bytes)
      — not owned by `harden-pipeline-isolation`; a small transport follow-up candidate.
  - GitLab: no run on this layout yet.
- Archive the change only after both platform runs are green on the moved layout.
  The GitHub change-request run is green; the branch-push suspension is recorded as a
  pre-existing transport issue, not a layout failure (user decision 2026-12-10:
  archive). The GitLab run remains to be proven on the moved layout.
- The follow-up change `harden-pipeline-isolation` builds on this layout and cites its paths.
