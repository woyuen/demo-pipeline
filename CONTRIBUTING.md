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
- **Commits are Conventional Commits** — `type(scope): summary in the
  imperative` (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`, `ci`,
  `build`, `perf`). The full convention is in [AGENTS.md](AGENTS.md).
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

## Reporting a problem

A broken gate, a false pass, or a product bug: open an issue that
reproduces it minimally — the gates that catch it will do the talking. The
deliberate bad samples in [docs/watch-it-fail.md](docs/watch-it-fail.md)
show the expected failure shape.
