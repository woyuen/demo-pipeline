# Contributing

This repository exists to be read, run, and — if you want — improved. The
full pipeline runs on every pull request, unprivileged, so your change is
proven by the same gates that prove the main branch.

## Setup

```sh
mise install        # the pinned local tooling (node, python, the hook scanners)
pnpm install        # frozen against the committed lockfile
pnpm hooks:install  # the lefthook gates (pre-commit, pre-push)
```

Then the hermetic sweep, which must be green before you propose anything:

```sh
pnpm lint && pnpm typecheck && pnpm test && pnpm test:py && pnpm build
```

What each command does is in [docs/commands.md](docs/commands.md); where
everything lives is [docs/repository-map.md](docs/repository-map.md); a
five-minute tour of the product is [docs/quickstart.md](docs/quickstart.md).

## The rules that matter

- **Only the pnpm scripts.** Never call `tsc`, `biome`, `vitest`, `pytest`,
  `ruff`, or any scanner directly — locally, in hooks, or in CI. The command
  surface is the contract.
- **Never bypass the gates.** `--no-verify`, a disabled rule, or a skipped
  scan is not a way to get green; fix the cause. Gate failures are the
  product here.
- **Test-first, hermetic.** No production code without a failing test; no
  network, wall-clock, or randomness dependence in tests. The bar is stated
  in full in [AGENTS.md](AGENTS.md).
- **Commits are Conventional Commits and signed** — `type(scope): summary
  in the imperative` (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`,
  `ci`, `build`, `perf`), signed with SSH or GPG (the procedure below). The
  full commit convention is in [AGENTS.md](AGENTS.md).
- **Pins move only through the procedure.** An image digest, tool version,
  or action SHA bump is a reviewable change with its own written steps:
  [docs/pins.md](docs/pins.md). Never hand-edit a digest without them.
- **Comments are dated pointers; docs move with behavior.** A comment states
  a fact, with its measurement date, and links the `docs/` narrative; when a
  gate, artifact, or script changes, its `docs/` page changes in the same
  commit ([docs/README.md](docs/README.md) is the reading order).

## What your pull request will run

Everything — the same pipeline as the trunk: the source gates (SAST,
secrets, IaC, SCA), the build and tests, and the full image chain ending in
the promotion. On a fork your token is read-only, so the registry writes
fail closed and the promotion never runs — that is the designed behavior,
not a bug ([what a fork sees](docs/reading-a-run.md)). You need no
repository secrets and no registry access to contribute.

**Pull requests go to GitHub, and only GitHub.** GitHub is the single
merge authority (squash); a GitLab merge request, when one is opened, is
verification-only and never merged — `main` reaches GitLab through the
ported history, so both trunk runs publish under the same history.

## Sign your commits

A signed history makes the identity behind every commit verifiable by both
platforms — the same provenance thesis the pipeline proves for images,
held for the history that builds them:

```sh
# SSH signing (or GPG if you already keep a key there)
ssh-keygen -t ed25519 -C "<your email>" -f ~/.ssh/git-signing
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/git-signing.pub
git config --global commit.gpgsign true
```

Then register the public key as a **signing key** (not an authentication
key) on GitHub (Settings → SSH and GPG keys, with "vigilant mode" enabled
to show the Verified badge) and on GitLab (Preferences → SSH Keys, usage
authentication + signing). Verify locally: `git log --show-signature -1`
answers that every commit you push is yours.

## Reporting a problem

A broken gate, a false pass, or a product bug: open an issue that
reproduces it minimally — the gates that catch it will do the talking. The
deliberate bad samples in [docs/watch-it-fail.md](docs/watch-it-fail.md)
show the expected failure shape.
