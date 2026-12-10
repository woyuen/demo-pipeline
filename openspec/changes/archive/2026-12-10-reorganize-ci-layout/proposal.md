# Proposal

## Why

The `ci/` tree is flat, so the architecture this project exists to demonstrate is invisible in its own layout: the GitLab job modules sit in the shared tree under `ci/templates/`, and two scripts that are GitHub-coupled — `ci/load-contract.sh` (it writes only to `$GITHUB_ENV`; GitLab injects dotenv contracts natively) and `ci/run-prune-transients.sh` (it speaks only to the `gh` CLI and the Actions REST API) — live beside the provider-agnostic core they do not belong to. The directory tree should show the adapter boundary at a glance, and the guard suites should keep it that way.

## What Changes

A move-only refactor with reference updates and zero pipeline behavior change: the same commands run in the same jobs with the same outcomes, proven by the wiring suites staying green and a full local emulation run.

- **`ci/common/` — the provider-agnostic core.** `gates/` (the Python gate package), `semgrep/` (the repository-owned rules, the rule-set builder, its pin list), `tools/` (`lib.sh`, the seven installers, `tool-images.env`, `tool-versions.list`), `wrappers/` (the twelve `run-*.sh` execution wrappers, `lint-py.sh`, `test-py.sh`, `py-tool.sh`, `baseline-commit.sh`, `grype-db.sh`), and the shared transient-artifact classification.
- **`ci/gitlab/` — the GitLab adapter.** The four job modules (from `ci/templates/`, flattened to `ci/gitlab/*.yml`) and `local-gitlab.sh`, the pinned local emulation entry.
- **`.github/scripts/` — the GitHub adapter's own plumbing.** `load-contract.sh` and `run-prune-transients.sh` move out of the shared tree into the adapter they serve; the transient-artifact classification stays in `ci/common/` because both adapters' wiring suites assert against it.
- Reference updates everywhere the moved files are named: both adapters' YAML, `lefthook.yml` (gate entry paths, schema-check glob), `package.json` (`lint:py`, `test:py`, `ci:local`), the guard and wiring suites under `test/gates/`, and the path constants inside the gates themselves. `PYTHONPATH=ci` becomes `PYTHONPATH=ci/common`.
- Repository-root computations in the moved scripts (`lib.sh`, `py-tool.sh`, `baseline-commit.sh`, `local-gitlab.sh`) gain the directory levels their new homes add.
- Documentation follows the layout: the README's pipeline section and the AGENTS.md rule language ("shell survives only as thin wrappers under `ci/`") name the new homes.
- The layout itself becomes a checked contract: the residual-shell inventory and the adapter wiring suites assert the new homes and that no provider-coupled script remains under `ci/common/`.

## Capabilities

### New Capabilities

None. The change introduces no new capability: it moves code and sharpens existing boundary contracts; every affected behavior is already owned by an existing capability.

### Modified Capabilities

- `build-toolchain`: the requirements naming the moved single-source files and adapter homes are updated — the pinned image and version files, the regctl installer, the GitLab job modules' location (`ci/templates/` → `ci/gitlab/`), the pre-commit schema-check glob, the image-pinning rule file, and the local emulation entry's home. The **Provider adapter boundary** requirement is sharpened to the three-role layout — the provider-agnostic core under `ci/common/`, the GitLab adapter under `ci/gitlab/`, GitHub-coupled plumbing under `.github/`, never in the shared tree — with a scenario asserting the guard suites enforce it.
- `pipeline-contracts`: the shared-wrapper requirement's locations change (`ci/` wrappers → `ci/common/wrappers/`, `PYTHONPATH=ci` → `PYTHONPATH=ci/common`).

## Impact

- All of `ci/` moves (~35 files); `.gitlab-ci.yml` includes change to `ci/gitlab/*.yml`; the three GitHub workflows' command prefixes and the composite actions' path references change; `lefthook.yml`, `package.json`, and the 22 test files under `test/gates/` get path-constant updates.
- `AGENTS.md` and the README follow the new layout (rule language, operator documentation).
- No pipeline behavior change: same gates, same commands, same verdicts, same images, same digests. `ci/tool-images.env` and `ci/tool-versions.list` keep their contents byte-for-byte — only their path changes.
- No application or API change: no route is touched, so nothing is BREAKING.
- No new dependency and no new security tool: the change introduces no scanner and no image; it only relocates the existing ones.

## Out of Scope

- Any pipeline behavior change — new gates, trigger policy, token permissions, or network isolation — those belong to the follow-up change `harden-pipeline-isolation`, which builds on this layout.
- Every deliberately rejected hardening from the audit discussion (the build/push split, protected environments, a durable signing key, zizmor): nothing here decides them.
- The product API and the application sources are untouched.
