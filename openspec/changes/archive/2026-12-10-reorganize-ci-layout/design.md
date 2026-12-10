# Design

## Context

See proposal.md for motivation. The facts that shape the approach: the repository's own guard architecture (the residual-shell inventory, the entry-order suite, and the two adapter wiring suites under `test/gates/`) already enumerates the CI tree mechanically, so a move-only refactor has an unusually strong safety net; the wiring suites compare the two adapters' commands entry-for-entry, so any missed reference fails a named check. Two scripts under `ci/` are GitHub-coupled today (`load-contract.sh` writes only to `$GITHUB_ENV`; `run-prune-transients.sh` speaks only to the `gh` CLI and the Actions REST API), while the transient-artifact classification they consume is a shared contract — both adapters' wiring suites assert their declarations against it.

## Goals / Non-Goals

**Goals:**

- A directory tree that shows the adapter boundary at a glance: provider-agnostic core, GitLab adapter, GitHub adapter.
- Zero pipeline behavior change: same commands, same gates, same verdicts, same images, same digests.
- The layout enforced by the guard suites, not just described by the README.

**Non-Goals:**

- Any new gate, trigger change, permission change, or network change (the follow-up change `harden-pipeline-isolation` owns those).
- Renaming any script or module: files keep their names, only their homes change (`gates` keeps its import name, so `PYTHONPATH=ci/common python3 -m gates.<module>` reads the same as before).
- Splitting or re-grouping the GitLab job modules: the four files move as-is, flattened from `ci/templates/` to `ci/gitlab/`.

## Decisions

### D1: The three-role tree

```
.gitlab-ci.yml                  GitLab entry (platform-required at the root)
ci/
  common/                       provider-agnostic core — no provider bytes
    gates/                      the Python gate package (import name unchanged)
    semgrep/                    pipeline-images.yml, semgrep-rules.sh, semgrep-rules.list
    tools/                      lib.sh, install-*.sh (7), tool-images.env, tool-versions.list
    wrappers/                   run-*.sh (12), lint-py.sh, test-py.sh, py-tool.sh,
                                 baseline-commit.sh, grype-db.sh
    transient-artifacts.list    the shared artifact classification
  gitlab/                       GitLab adapter
    check.yml build.yml package.yml secure.yml    (from ci/templates/, flattened)
    local-gitlab.sh             the pinned local emulation entry
.github/
  workflows/                    unchanged
  actions/                      fetch, publish, node-setup, image-run (unchanged)
  scripts/                      load-contract.sh, run-prune-transients.sh
```

Rationale: `.github/` is platform-imposed, so symmetry argues for `ci/gitlab/` as our chosen mirror of it; `ci/common/` names the shared core the adapters call. The asymmetry (GitHub's adapter home is a platform convention, GitLab's is ours) is documented here once.

### D2: The two GitHub-coupled scripts leave the shared tree

`load-contract.sh` and `run-prune-transients.sh` move to `.github/scripts/`, beside the adapter they serve. The transient-artifact classification stays in `ci/common/` (not `.github/scripts/`, as first sketched): both adapters' wiring suites assert their artifact declarations against it, so it is a shared contract even though only the GitHub prune deletes from it. This keeps the invariant honest: everything under `.github/scripts/` speaks a GitHub mechanism; everything under `ci/common/` speaks to no provider.

### D3: Grouping granularity inside `ci/common`

Four directories, named after the project's own rule vocabulary: `gates/` (verdict logic, Python), `tools/` (how tools are pinned and installed, plus the pin files), `wrappers/` (the thin uniform executors — the `run-*` family plus the Python-tooling and baseline helpers), `semgrep/` (the whole Semgrep concern: rules, builder, pin list). No deeper sub-grouping of the wrappers by pipeline stage: the `run-*` family's uniformity is the design, the name prefixes already encode function, and a stage-themed level would add depth without adding information.

### D4: The interpreter import path

`PYTHONPATH=ci` becomes `PYTHONPATH=ci/common` in every adapter job, hook invocation, and documentation; the package import name stays `gates.<module>`.

### D5: Repository-root computations gain their levels

`lib.sh` (root resolved from the sourcing installer's `$0`), `py-tool.sh`, `baseline-commit.sh`, and `local-gitlab.sh` compute the repository root relative to their own location; their new homes add one or two directory levels. These are the classic move-refactor traps; the hermetic tests that run the scripts from temporary copies catch a wrong depth immediately, and the affected tests are updated in the same slice as the move.

### D6: The layout becomes a guarded invariant

The change is red-first: the layout guard (an extension of the residual-shell inventory's checked set) is written and fails against the current flat tree, then the moves turn it green. The guard asserts the three homes and that no script under `ci/common/` references a provider mechanism (`GITHUB_ENV`, the `gh` CLI, `gitlab-ci-local`), matching the sharpened Provider adapter boundary scenario in the delta.

### D7: Application order keeps every suite green per slice

Families move in dependency order — `tools/` first (its sourcing consumers update their `. ci/lib.sh` path), then `wrappers/`, `gates/`, `semgrep/`, the GitLab adapter, the GitHub plumbing, then the wholesale prefix updates in both adapters' YAML — each slice updating its test-constant twins so the full suites stay green between slices.

## Provider adapter boundary (the file map this change creates)

| Role | Files |
| --- | --- |
| Provider-agnostic | everything under `ci/common/` |
| GitLab-specific | `.gitlab-ci.yml`, `ci/gitlab/*.yml`, `ci/gitlab/local-gitlab.sh` |
| GitHub-specific | `.github/workflows/*.yml`, `.github/actions/*`, `.github/scripts/load-contract.sh`, `.github/scripts/run-prune-transients.sh` |

## Testing: unit / integration / e2e split

- **Unit (hermetic pytest, offline):** the existing gate and script tests keep their level — they exercise the moved scripts from temporary copies with stubbed tools, catching root-depth and path bugs. The new layout guard is unit-level: it parses the tree, executes nothing, and is deterministic by construction.
- **Integration (hermetic pytest, offline):** the two wiring suites parse both adapters' YAML and enforce command parity, artifact classification, and (after this change) the new path prefixes and homes; the pre-commit schema checks re-glob `ci/gitlab/*.yml`.
- **End-to-end (offline):** `pnpm ci:local` runs the full GitLab adapter through the pinned emulator over the reorganized files — the structural proof available without a platform. The real platforms prove their own facts on the next push; the local run's documented fidelity boundary is unchanged.

## Pinned versions and digests

No pinned version or digest changes. `tool-images.env` and `tool-versions.list` move byte-for-byte (only their path changes); the update mechanism is unchanged — an explicit, reviewable change that bumps the tag, resolves the new digest, and re-runs every gate it feeds. The Semgrep rules configuration moves with its recorded digest unchanged. Local Semgrep and Kingfisher runs keep consuming the same digest-pinned images as CI from the same single file, now at `ci/common/tools/tool-images.env`.

## OIDC trust flow

Untouched by this change. The previously documented platform facts stand: the registry token endpoint authenticates HTTP Basic credentials only, so no OIDC id_token exchange exists for registry credentials, and the signing path stays the in-step ephemeral key pair. No issuer, audience, or subject claim changes.

## Rejected alternatives

- **Shallow carve-out (keep the common core at `ci/` root, move only `ci/gitlab/` and the GitHub plumbing):** lower ripple (~4 include lines instead of ~30+ command prefixes), but it leaves the three-role split invisible and `PYTHONPATH=ci` asymmetric with the new homes. The full split is the architecture this project demonstrates; the ripple is bounded and mechanically guarded.
- **Composite-action form for the contract loader** (inline the loader into a new `.github/actions/load` composite, replacing the ~10 repeated `run:` steps with `uses:`): rejected — the loader's logic would live inside a YAML run block, complicating the hermetic script test that exists today; the call sites stay one-liners either way, so no real DRY gain. The plain file move keeps `test_load_contract.py` a script test.
- **Stage-themed sub-grouping of the wrappers** (`wrappers/analyze/`, `wrappers/supply/`, `wrappers/image/`): rejected — adds a level that names nothing the `run-*` prefixes do not already name, and breaks the flat uniform family the shell-survivors rule describes.
- **Renaming `ci/templates/` to `ci/gitlab/templates/` instead of flattening to `ci/gitlab/*.yml`:** rejected — one directory, four files; the extra level adds nothing now that the parent directory already names the provider.

## Risks / Trade-offs

- [A missed path reference in an adapter, hook, or test] → the wiring suites (entry-for-entry parity), the entry-order suite, and the residual-shell inventory enumerate the surface; a miss fails a named check, and the red-first layout guard bounds the end state.
- [Root-depth arithmetic bugs in moved scripts] → the hermetic tests run each script from a temporary copy; a wrong depth fails immediately with the script's own fail-closed message naming the missing file.
- [Diff noise hiding a real change in the moves] → every moved file is byte-identical; review uses the rename-aware diff, and `ci/tool-images.env` / `tool-versions.list` content equality is checkable at a glance.
- [The local emulator resolving the new includes] → proven by the final task's `pnpm ci:local` run over the moved `ci/gitlab/*.yml` before the change is considered done.

## Migration Plan

Apply the slices in D7 order, each slice keeping `pnpm lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, and `pnpm test:py` green. Rollback is reverting the slice commits — pure moves, no data or generated state. The platform runs after the final slice prove the adapters end to end; their outcome changes nothing in the tree.
