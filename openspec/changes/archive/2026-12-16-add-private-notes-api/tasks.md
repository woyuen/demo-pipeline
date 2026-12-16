# Tasks

## 1. Schema and the data layer

- [x] 1.1 Red — write the data-layer tests against an interface with an
  ephemeral on-disk SQLite per test: create a user, find by email, create a
  note owned by its account, list only a given owner's notes, read/update/
  delete by id for the owner, and a deliberately bad sample — content that
  is a SQL injection payload stored and returned verbatim, and a foreign
  owner's id resolving to nothing for every operation. Verify red with
  `pnpm test` (no domain tables, no data layer).
- [x] 1.2 Green — add `migrations/0002_private_notes.sql` (users with
  unique email, password_hash, role; notes with owner foreign key cascading
  on deletion) and implement the data access over `node:sqlite` with
  parameterized statements only, foreign keys enabled per connection.
  Verify `pnpm test` is green.
- [x] 1.3 Verify the migration runner stays honest: apply `0002` twice,
  confirm nothing applies twice, and confirm `pnpm db:migrate` names the
  applied files in order against a temporary database.

## 2. The security core, unit level

- [x] 2.1 Red — write the hasher interface tests with cheap injected
  parameters: hash/verify under both families, verification detecting the
  family by the stored hash's own prefix, the rehash contract (inactive
  family or weak parameters → a new hash in the active family at the
  configured parameters), a stored hash with no recognized prefix failing
  closed with no hash material in the error, and the startup enum refusing
  values outside the pinned set by name. Verify red with `pnpm test`.
- [x] 2.2 Green — implement the hasher interface with the argon2id and
  bcrypt adapters (injected strength parameters, hard production defaults)
  and add `bcrypt`, `argon2`, and their type packages pinned exactly to
  `package.json` with the lockfile committed. Verify `pnpm test` and
  `pnpm typecheck`.
- [x] 2.3 Red — write the token service tests with an injected secret and
  injected clock: sign/verify round-trip, the one-hour expiry (verified at
  and past the boundary), a foreign-algorithm header rejected, a wrong
  secret rejected. Verify red with `pnpm test`.
- [x] 2.4 Green — implement the token service (HMAC-SHA-256 pinned at sign
  and verify, one-hour lifetime) and add `jsonwebtoken` and its type
  package pinned exactly. Verify `pnpm test` and `pnpm typecheck`.
- [x] 2.5 Red — write the boot validator tests: constructing the app with
  the token secret missing, shorter than 32 characters, the hash algorithm
  outside the pinned set, and the database path missing — each exits
  non-zero naming the offending input, before any route is served. Verify
  red with `pnpm test`.
- [x] 2.6 Green — implement the fail-closed startup validator walking the
  required environment. Verify `pnpm test` is green.

## 3. The auth routes, integration level

- [x] 3.1 Red — extend the supertest suite with the auth scenarios:
  register 201 with no password or hash material anywhere in the body,
  register 409 on a duplicate email, register 400 with field-level details
  outside the 8-to-72-byte password bounds; login 200 with a verifying
  one-hour token, login 401 with byte-identical bodies for the unknown
  email and the wrong password, the login rehash visible as the stored
  hash switching to the active family, the expired token and the
  foreign-algorithm token both answering 401 on a protected probe; and the
  log hygiene scenario — a captured log sink shows no password or hash
  material on any register or login path. Add the walking-skeleton
  lifecycle test (register → login) that the later groups complete. Verify
  red with `pnpm test`.
- [x] 3.2 Green — implement the register and login routes and their
  services over the injected hasher, token service, and data layer.
  Verify `pnpm test` is green.

## 4. The notes routes, integration level

- [x] 4.1 Red — extend the supertest suite with the notes scenarios:
  create 201 owned by the caller, 401 without a token, 400 outside the
  content bounds; list 200 returning only the caller's notes in a
  two-account sample and empty for a fresh account; read 200 for the
  owner and 404 byte-identical for a foreign owner and a nonexistent id;
  PUT 200 for the owner, 404 byte-identical for a foreign owner, 400 on
  invalid content, and 405 for PATCH; delete 204 for the owner (a
  subsequent read 404) and 404 for a foreign owner with the note still
  readable by its owner. Verify red with `pnpm test`.
- [x] 4.2 Green — implement the notes routes with Zod-validated payloads,
  the token's account as the only owner source, and the 404/403/401 pins
  of the spec. Verify `pnpm test` is green.

## 5. The admin route, integration level

- [x] 5.1 Red — extend the supertest suite with the admin scenarios:
  204 for an admin deleting another account with the cascade visible (the
  deleted user's note id answers 404 afterwards), 403 for a non-admin,
  403 for an admin targeting their own account, 401 unauthenticated.
  Verify red with `pnpm test`.
- [x] 5.2 Green — implement the admin route with the role check and the
  self-deletion guard. Verify `pnpm test` is green.

## 6. The end-to-end lifecycle

- [x] 6.1 Complete the walking-skeleton lifecycle test into the full
  contract: register → login → create → list → update → delete, then the
  admin flow with the cascade. Verify `pnpm test` is green and the suite
  stays hermetic (no network, no wall-clock, no shared state).

## 7. Rule-file sync and documentation

- [x] 7.1 Sync the rule files to the shipped contract: the `AGENTS.md`
  route list names the eight `/v1` routes; `openspec/config.yaml`'s
  endpoint surface lists them, the out-of-scope line drops "note
  listing/updates beyond the listed routes" (listing and update are now
  in scope), and the stack line's `better-sqlite3` becomes the stdlib
  `node:sqlite` the bootstrap shipped; the versioned-prefix convention
  line stays untouched — the routes now honor it. Verify each file
  states exactly what the spec delta pins.
- [x] 7.2 Document the local run in the README: the environment the app
  requires (token secret at 32+ characters with a placeholder-only
  generation snippet, the hash algorithm, the database path), the eight
  `/v1` routes with their status codes, and the `pnpm db:migrate` and
  `pnpm serve` commands. Verify the documented codes match the spec delta and
  no real credential appears.

## 8. Integration sweep

- [x] 8.1 Run the complete pinned set and report the real output: `pnpm
  lint`, `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm build`, and
  `pnpm test:py`. Verify every command exits 0.

## 9. User-directed follow-ups (post-completion decisions, 2026-12-16)

- [x] 9.1 Split the data layer into one repository per entity:
  `src/data/users/` and `src/data/notes/` (interface and SQLite
  implementation beside each other) over one shared connection opened by
  `openSqlite`; the unified `data/store.ts`/`data/sqlite.ts` are gone. The
  data-layer tests are split the same way; design D1/D7 record the shape.
- [x] 9.2 Make `argon2id` the default hash algorithm when
  `HASH_ALGORITHM` is absent (any present-but-unknown value still refuses
  the boot naming it); the boot validator resolves the environment to a
  `BootConfig` so the semantics live in one module. `.env.example` carries
  the new variables (`TOKEN_SECRET` with a `TO_REPLACED` placeholder,
  `HASH_ALGORITHM=argon2id`, `DATABASE_PATH`).
- [x] 9.3 Environment loading without a dotenv dependency: the pnpm
  scripts that read the environment use the Node-native
  `--env-file-if-exists=.env` flag (`start`, `serve`, `db:migrate`); the
  README documents the `.env.example` → `.env` flow.
- [x] 9.4 Separate migration from the boot: the server never applies
  migrations; a read-only `pendingMigrations` check at boot refuses to
  serve naming the pending files and pointing at `pnpm db:migrate`
  (verified end to end against a temporary database). CI needs no
  migration step — the suite is hermetic and no CI job starts the server
  (design's Migration Plan records why, so it is not lost).
- [x] 9.5 Log-path fix found by the code self-review: the request log
  captured `req.path` at `finish` time, which the mounted router had
  already rewritten — inconsistent paths across success and error
  responses. The path is now captured at request entry from
  `req.originalUrl`, and the hygiene test's non-vacuous assertion is real.

## Workflow follow-up

- First real pipeline run (the standing measured-facts pattern): record the
  new `bcrypt`, `argon2`, and `jsonwebtoken` entries appearing in the SCA
  report and both SBOM formats — the gates scanning the product they were
  built to scan.
- Confirm every security scenario has been observed failing on its
  deliberate bad sample before archiving (the cross-user 404, the
  cross-role 403, the injection-literal round-trip, the credential
  material never in responses or logs).
- Archive the change after review.
