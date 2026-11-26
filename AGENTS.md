# Project instructions

demo-pipeline is a deliberately small Node.js/TypeScript API for private notes
whose point is to demonstrate a secure supply chain. Product code stays minimal;
the pipeline, its gates, and the security behaviors they prove are the deliverable.

## Working rules

- Test-first, always: failing test (red), minimal implementation (green), then
  refactor with tests still green. No production code without a failing test.
- Simplest first: go for the smallest solution that does the job and add
  complexity only when nothing simpler works; every moving part must earn
  its place.
- Prefer existing tools: before writing code, check whether a mainstream
  tool or library already solves the problem and propose using it.
  Re-implementing what the ecosystem already provides must be the justified
  exception, not the default.
- Tests are hermetic: no network, no wall-clock or randomness dependence, no
  shared mutable state. Inject clock, IDs, and database paths.
- Before proposing a change, run `pnpm lint`, `pnpm typecheck`, `pnpm test`, and
  `pnpm build`; report real output.
- Use only the pnpm scripts. Do not call `tsc`, `biome`, `vitest`, or other tools
  directly, locally, in hooks, or in CI.
- Never bypass hooks (`--no-verify`), disable a rule, or skip a scan to get green.
- Keep CI logic in provider-agnostic POSIX shell scripts under `ci/`; provider
  YAML only wires them together.
- All code, comments, commits, and OpenSpec artifacts are written in English.

## Communication

- Prefer short, synthetic answers. Expand only when explicitly asked.

## Domain and security behaviors

- Routes: `POST /auth/register`, `POST /auth/login`, `GET /notes/:id` (owner),
  `DELETE /admin/users/:id` (admin). The full contract lives in the specs.
- Passwords use a slow salted hash and never appear in responses or logs.
- A user must never read another user's note (IDOR); a non-admin must never
  delete a user (privilege escalation). SQL is parameterized.
- JWT secret and credentials come from the environment at runtime; never commit
  them, hardcode them, or give them a usable default.

## Secrets

- Never read, print, copy, or edit secret files: `.env`, `.env.*`, key material
  (`*.pem`, `*.key`, `*.p12`, …), cloud and CLI credentials, or SSH/GPG material.
- Only `.env.example`, `.env.sample`, and `.env.template` may be read or edited.
- Never run commands that reveal process environment secrets (`printenv`, `env`,
  `set`) or dump credential stores.
- Use placeholders in examples; generate test credentials at runtime inside tests.

## Safety on the host

- Work only inside this repository. Do not modify the host: no `sudo`, no global
  installs, no changes under `$HOME` outside the project, no service management.
- Never rewrite Git history, force-push, or delete branches. `git push` and
  destructive resets are blocked; ask the user instead.
- Ask before deleting files or directories, dropping databases, or pruning
  Docker state.

## OpenSpec

- Planning lives in `openspec/`; read `openspec/config.yaml` for project context
  and per-artifact rules before generating any artifact.
