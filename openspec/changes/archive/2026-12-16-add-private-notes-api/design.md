# Design

## Context

See `proposal.md` — Why, for the motivation. The state that shapes this
design:

- The product today is the bootstrap stub: `createApp({ readiness })` in
  `src/app.ts` mounts helmet and a `/health` route over an empty `/v1`
  router; `src/db/migrate.ts` runs forward-only `NNNN_name.sql` migrations
  from `migrations/` over the stdlib `node:sqlite` (`DatabaseSync`) with an
  injected clock; `0001_init.sql` created the tracking table only — domain
  tables were explicitly left to this change.
- The constitution's stack line names `better-sqlite3`; the bootstrap
  actually shipped the dependency-free stdlib `node:sqlite`. This change
  follows the code and syncs the stale line (the rule-file sync task).
- Established facts: express 5.3.0 and zod 4.6.7 are already pinned
  dependencies; tests run through vitest + supertest against the app
  in-process (no listener — `src/server.ts` owns `listen`); the command
  surface is the pinned pnpm scripts only.
- The pipeline needs no change: the node jobs already run `pnpm test` /
  `pnpm build` in the pinned container, and the SCA/SBOM gates scan the
  committed lockfile — new dependencies appear in the next run's evidence
  automatically. No image reference or digest is touched; the local/CI
  Semgrep and Kingfisher digest sharing and the OIDC facts are unaffected
  (no new tool, no token-exchange path).
- The user decisions this design records: full CRUD including listing and
  update (a complete, standard shape for the showcase), the bootstrap's
  `/v1` router kept (a recorded reversal — the earlier decision to drop
  the prefix was withdrawn as not worth the churn), cross-user → 404 and
  cross-role → 403, PUT without PATCH, the admin self-deletion guard in,
  and rule-file lines synced rather than left contradicting the spec.

## Goals / Non-Goals

**Goals:**

- The eight-route contract of `specs/notes-api/spec.md`, implemented
  test-first through the pinned pnpm scripts, with every security behavior
  demonstrated by a test that fails without it.
- An auth core whose configuration story mirrors the pipeline's: validated
  fail-closed at startup, crypto-agile by design, compensating controls
  documented where the constitution excludes features (no refresh, no
  revocation → short expiry; no rate limiting → named accepted limit).
- Hermetic tests throughout: ephemeral database per test, injected secret,
  injected clock, cheap injected hashing parameters — no network, no
  wall-clock, no shared state.

**Non-Goals:**

- No refresh tokens, logout, revocation, email verification, password
  reset, rate limiting, frontend, or multi-tenancy — the constitutional
  exclusions, kept; the two former exclusions this change re-opens
  (listing, update) move into scope by the recorded decision.
- No partial update (no PATCH), no admin listing/creation routes, no
  timestamps in payloads (no wall-clock-derived response values), no
  second API version (the kept `/v1` mount is the only one).
- No pipeline or gate change of any kind.

## Decisions

**D1 — Layering and injection, following the established pattern.**
HTTP routes parse and validate; services own the decisions (login,
ownership, upgrade); data access sits behind per-entity repository
interfaces the services consume. Everything the services need from the
world — hasher, token signer/verifier, clock, database path, log sink — is
injected through the `createApp` options, extending the bootstrap's
`readiness` injection: tests build the app with test doubles or cheap
parameters and drive it through supertest; `server.ts` alone wires the real
environment.

**D2 — Crypto-agile password hashing.**
A `PasswordHasher` interface with two adapters: argon2id (the default) and
bcrypt (cost 12). The active algorithm is one environment value validated
against the pinned set at startup — when the value is absent, argon2id is
the default (user decision, 2026-12-16); anything present-but-unknown exits
non-zero naming the value (the sketch's silent fall-through — an unknown
value hashing as argon2 anyway — is exactly the divergence the fail-closed
rule forbids).
Verification detects the stored hash's family by its own prefix
(`$argon2…`, `$2a$`/`$2b$`); a stored hash matching no known prefix fails
the login closed. On success, the login service persists a rehash when the
stored family is inactive or its parameters are weaker than configured —
the migration path that never needs a big-bang reset. Passwords are capped
at 72 bytes because bcrypt silently truncates beyond that; the cap is
honest under both algorithms. Strength parameters (bcrypt cost, argon2
memory/iterations) are injectable: hard production defaults, cheap test
values — the security behavior is identical at any cost, only the
constant changes. Rejected: a single algorithm (no agility story — the
CBOM then points at crypto the app cannot move); a stored algorithm
column (the hash prefixes are self-describing); hand-rolled hashing
(never).

**D3 — One-hour HMAC-SHA-256 token.**
The algorithm is pinned at both sign and verify (the alg-confusion attack
is the classic JWT lesson); any other header algorithm fails verification.
The one-hour expiry is the documented compensatory control for the absent
refresh/revocation. The secret comes from the environment with a 32+
character gate; no default, ever — an absent or weak secret refuses the
boot (D6). Tests assert lifetime and rejection deterministically with an
injected secret and injected clock, exactly as the constitution's hermetic
rule prescribes (a JWT verified at a fixed wall-clock time is a defect).

**D4 — Anti-enumeration.**
Login failures are indistinguishable: unknown email and wrong password
produce the identical 401 body, computed through one path. Register's 409
on a duplicate email is the named, accepted tradeoff — registration is
public by design and silently creating a second account behind a uniform
response buys nothing for this demo. Rejected: pretending the account
absence (misleading UX, and the spec's honesty rules would suffer).

**D5 — Status pins, each with its reason.**
Cross-user note access — read, update, delete, and listing by construction
— answers 404, byte-identical to a nonexistent id: never confirm that
another user's note exists. Cross-role admin access answers 403: the
refusal is explicit, because the caller's identity is not the secret —
the route's existence is not sensitive. An admin cannot delete their own
account (403): the lockout guard, two lines, one scenario. The listing
filters by the token's account in the query itself — a leak would require
the query to lie.

**D6 — Fail-closed startup validation.**
One boot-time validator walks the required environment before any route
exists and resolves it to the configuration the process runs on (`BootConfig`,
so the environment's semantics live in one module): token secret present and
≥32 characters, hash algorithm inside the pinned set or absent (→ argon2id),
database path present. Each failure exits non-zero naming the missing or weak
input — the application-side mirror of the gates' preparation pattern: the
app does to its environment what the pipeline does to its inputs. Tests drive
it by constructing the app with each input removed in turn and asserting the
named refusal.

**D7 — Persistence and migration.**
`migrations/0002_private_notes.sql` creates `users` (id, unique email,
password_hash, role) and `notes` (id, owner_id, content) with the notes
foreign key cascading on owner deletion — the admin route's cascade is the
database's, not the service's. One repository interface per entity
(`UserRepository`, `NoteRepository` in `src/data/<entity>/`, interface and
SQLite implementation beside each other) over one shared connection opened
by `openSqlite` — one transaction scope, one cascade scope. All statements
through `node:sqlite` parameterized handles; foreign keys enabled per
connection. Forward-only, ordered, applied by the existing runner with its
injected clock.

**D8 — The versioned router kept, as shipped.**
The eight routes mount under the bootstrap's existing `/v1` router — the
mount the app has carried since the first change, empty until now.
`/health` stays unversioned as orchestrators probe it. Keeping the prefix
buys a matching constitution (the versioned-prefix convention line needs
no edit) and one less code change; the recorded earlier decision to drop
it was reversed as not worth the churn. Rejected: mounting at the root —
a marginally smaller diff that buys nothing and costs a convention edit.

**D9 — Dependencies, each earning its place.**
`bcrypt`, `argon2`, `jsonwebtoken` (plus their type packages) pinned
exactly, installed through the committed lockfile, consumed through their
published prebuilt binaries — the slim runtime image stays toolchain-free,
and a missing prebuild fails the build closed. `bcryptjs` rejected: pure
JavaScript, several times slower at the same cost on the login path.
`helmet` stays — the bootstrap already shipped it and the marginal cost is
zero (an earlier suggestion to reject it is corrected here: the code check
showed it present). No new security tool: the SAST/SCA/secrets gates that
will scan this code are the existing ones.

**D10 — No timestamps in payloads.**
Note and account responses carry no wall-clock-derived values; the only
timestamps in the system remain the migration tracker's, already injected.
Fewer moving parts, and the contract's scenarios stay deterministic by
construction rather than by clock discipline.

## Risks / Trade-offs

- [Native modules in the image] → prebuilt binaries resolve on the glibc
  slim runtime; a missing prebuild is a build-time failure, not a runtime
  surprise; the SBOM and SCA evidence name the packages from the next run.
- [Cheap test hashing parameters could look like a weakened check] → the
  scenarios assert the behavior (no material in responses, indistinguishable
  failures, rehash on login), not the constant; production defaults are
  hard-coded where tests cannot reach them.
- [No rate limiting on login] → an accepted limit, named here and in the
  proposal; the short token lifetime bounds what a stolen token buys.
- [The 404 pin costs a little debuggability] → accepted: a 403 on
  cross-user reads would confirm which ids exist; the spec's
  indistinguishability scenario is the product.

## Migration Plan

One forward-only migration (`0002`); no data to carry. Rollback is revert
of the commit — the tracking table is per-database, and no deployed
database exists (the demo's registry images ship the code, not a volume).
CI runs the change through the existing jobs unchanged; the first real run
records the new packages in the SCA/SBOM evidence per the standing
measured-facts pattern.

**Migration is separated from the boot** (user decision, 2026-12-16):
`pnpm db:migrate` is the only thing that applies migrations; the server
never mutates the schema at startup. The boot performs a read-only check
(`pendingMigrations`) and refuses to serve — naming the pending files and
pointing at the script — when the schema is behind. Consequences, recorded
so they are not lost:

- **CI needs no migration step.** The test suite is hermetic: every test
  creates an ephemeral on-disk SQLite and applies the migrations to it
  itself, and no CI job starts the server (the `build` job compiles, the
  `test` job runs the suite, the image jobs never execute the app). A
  CI-provided `DATABASE_PATH` would introduce shared mutable state across
  runs — the opposite of the hermeticity rule. Verified 2026-12-16: the
  full suite passes with `DATABASE_PATH`/`TOKEN_SECRET` empty in the
  environment. If a smoke-test job that starts the built image is ever
  added, the migration belongs in that job, before the server — not in the
  shared jobs.
- Deployment runs `pnpm db:migrate` against its volume before
  `pnpm serve`; the containerized server (the Dockerfile `CMD`) refuses to
  start on a schema that is behind, with the same named refusal.

## Test Plan — the pyramid split and why each level

- **Unit (no HTTP, no I/O): the security core.** The hasher interface
  (both families, prefix detection, rehash contract, unknown-prefix
  refusal, the startup enum), the token service (sign/verify, expiry,
  foreign algorithm, wrong secret — injected secret and clock), the boot
  validator (each missing input named), the schemas. These live here
  because the behaviors are pure decisions, and pure decisions test
  fastest and fail clearest.
- **Integration (supertest + ephemeral on-disk SQLite): the route
  contracts.** Every scenario of the spec delta, including the
  indistinguishability checks (byte-identical 401/404 bodies), the
  injection-literal storage, the log hygiene (captured log sink), and the
  cascade after admin deletion. These live here because routing,
  validation, and persistence compose here and nowhere else.
- **End-to-end (few): the lifecycle the constitution's pyramid calls
  for.** Register → login → create → list → update → delete, then the admin
  flow through the cascade. Written as a walking skeleton in the first red
  route task and completed green with the last — one test that proves the
  whole contract composes.

## Open Questions

None — the user decisions are recorded above; the remaining values
(hash cost, argon2 parameters, the 72-byte cap, the 32-character secret
floor) are pinned in this design and asserted by the scenarios.
