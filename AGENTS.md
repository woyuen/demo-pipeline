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
- Before proposing a change, run `pnpm lint`, `pnpm typecheck`, `pnpm test`,
  `pnpm build`, and `pnpm test:py`; report real output.
- Use only the pnpm scripts. Do not call `tsc`, `biome`, `vitest`, `pytest`,
  `ruff`, or other tools directly, locally, in hooks, or in CI.
- Never bypass hooks (`--no-verify`), disable a rule, or skip a scan to get green.
- Gate logic (input validation, report parsing, verdicts, cross-checks) lives
  in the stdlib-only Python package `ci/common/gates/`; every gate preparation fails
  closed, naming what is missing, and writes its contract as a dotenv
  artifact consumed by the execution job. Shell survives only as thin,
  uniform execution wrappers under `ci/common/wrappers/` (the `run-*.sh`
  family, the Python-tooling helpers) with the installers under
  `ci/common/tools/` and the database prefetch beside them; provider YAML
  only wires them together. Gate tests
  are hermetic under pytest (`ci/common/gates/tests/`); the Python is linted by ruff
  chained into `pnpm lint:py`.
- Documented exception (user decision 2026-12-02, second measure; the
  trivial image-flow pairs merged in the pipeline-duration-optimization
  change): the image build, the SBOM catalogue and the promotion are single
  jobs — their trivial inputs are guarded fail-closed in their POSIX-sh
  wrappers (naming what is missing; the promotion audits its evidence set
  in-job before the copy), because the official tool images they run in
  ship no `python3` and no preparation moves into them. The wrappers carry
  no gate policy of their own, their guards are hermetically tested under
  pytest, and every non-trivial preparation (parsing, argv computation,
  cross-checks) stays Python on `PYTHON_IMAGE`.
- All code, comments, commits, and OpenSpec artifacts are written in English.
- Commits follow the Conventional Commits specification: `type(scope):
  summary in the imperative mood`. Types: `feat`, `fix`, `docs`, `test`,
  `refactor`, `chore`, `ci`, `build`, `perf`; the scope names the touched
  area (`promotion`, `sast`, `gates`, `gitlab`, `github`, `cache`, …);
  a breaking change carries `!`; the body explains the why and, when a
  platform fact motivated the change, names its measurement and date.

## Communication

- Prefer short, synthetic answers. Expand only when explicitly asked.

## Domain and security behaviors

- Routes: `POST /v1/auth/register`, `POST /v1/auth/login`, `GET /v1/notes`,
  `POST /v1/notes`, `GET /v1/notes/:id`, `PUT /v1/notes/:id`,
  `DELETE /v1/notes/:id` (owner), `DELETE /v1/admin/users/:id` (admin). The
  full contract lives in the specs.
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
