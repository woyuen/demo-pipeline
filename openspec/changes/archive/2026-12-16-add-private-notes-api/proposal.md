# Proposal

## Why

The product is still the bootstrap stub — `src/` serves a health check while
the pipeline around it demonstrates every supply-chain practice: the
fortress guards nothing a recruiter can point at. The private-notes domain
the project was chartered for (and that the coming showcase documents) must
exist as real routes whose security behaviors are the demonstrable product
contract.

## What Changes

- A new capability `notes-api`: eight routes under the existing `/v1`
  prefix — `POST /v1/auth/register`, `POST /v1/auth/login`,
  `GET /v1/notes`, `POST /v1/notes`, `GET /v1/notes/:id`,
  `PUT /v1/notes/:id`, `DELETE /v1/notes/:id`,
  `DELETE /v1/admin/users/:id` — with payloads, status codes, and a
  machine-readable error body defined in the spec delta before any
  implementation.
- The auth core, three deliberate designs:
  - **Crypto-agile password hashing**: both argon2id and bcrypt supported,
    the active algorithm selected from environment configuration and
    validated fail-closed at startup (unknown values refuse the boot naming
    them); login verifies by the stored hash's own prefix and rehashes to
    the active algorithm (or to hardened parameters) on success.
  - **A one-hour HMAC-SHA-256 token**: the algorithm pinned at both sign and
    verify, the expiry the documented compensatory control for the
    constitutionally absent refresh/revocation, the secret from the
    environment with a minimum-length gate.
  - **Anti-enumeration**: login failures (unknown email, wrong password)
    respond identically; register's 409 on duplicate email is the named,
    accepted tradeoff.
- **Fail-closed startup validation**: the process refuses to start, naming
  each missing or weak input (token secret absent or under 32 characters,
  unsupported hash algorithm, missing database path) — the application-side
  mirror of the gates' preparation pattern.
- **Status pins for the security stories**: cross-user note access (read,
  update, delete, list) answers 404, indistinguishable from a nonexistent
  id and never confirming another user's note; cross-role admin access
  answers 403; an admin cannot delete their own account; the listing
  returns only the caller's notes.
- `migrations/0002_private_notes.sql`: users and notes tables, notes
  cascade-deleted with their owner (forward-only, ordered).
- New pinned dependencies `bcrypt`, `argon2`, `jsonwebtoken` (plus their
  type packages) — exact versions, committed lockfile; the existing
  SCA/SBOM gates pick them up automatically on the next run. No new
  security tool is introduced; the SAST/SCA/secrets gates that scan the
  product are unchanged.
- The domain routes land under the bootstrap's existing `/v1` router mount,
  empty until now and kept as shipped (a recorded reversal: the prefix is
  cheap, the mount already exists, and the versioned-prefix convention then
  needs no edit). `GET /health` stays unversioned and untouched.
- **Rule-file sync** (user-approved): the route list in `AGENTS.md`, the
  endpoint-surface enumeration and the out-of-scope line in
  `openspec/config.yaml` (listing and updates move into scope; the stack
  line's stale `better-sqlite3` wording becomes the stdlib `node:sqlite`
  the bootstrap actually implemented), and the README's local-run
  prerequisites. The versioned-prefix convention stays as written — the
  routes now honor it.
- Nothing is BREAKING: no existing public route changes; the health
  contract is untouched.

## Capabilities

### New Capabilities

- `notes-api`: the private-notes API contract — authentication
  (registration, login, token), owner-only note access (list, create, read,
  update, delete), admin-only user deletion, machine-readable errors, and
  the fail-closed configuration behavior they all rest on.

### Modified Capabilities

- None. `service-health` and the supply-chain/pipeline capabilities are
  untouched by this change.

## Impact

- Product code: `src/` grows the routes, services, data access, hashing
  wrapper, token service, and boot validator behind injected interfaces
  (the established `createApp` options pattern); `migrations/` gains
  `0002_private_notes.sql`; persistence stays the stdlib `node:sqlite`
  (`DatabaseSync`), dependency-free as the bootstrap shipped it.
- Dependencies: `bcrypt`, `argon2`, `jsonwebtoken` (+ types) pinned exactly
  in `package.json`; native packages consumed through their published
  prebuilt binaries; the lockfile and the SCA/SBOM evidence grow on the
  next pipeline run.
- Tests: the full security-behavior matrix (IDOR 404s, privilege 403,
  injection-literal storage, credential material never in responses or
  logs) as unit/integration/e2e per the constitution's pyramid, hermetic
  (ephemeral database per test, injected secret, injected clock, cheap
  injected hashing parameters).
- Rule files and docs: `AGENTS.md`, `openspec/config.yaml`, `README.md` as
  listed above.

Out of scope: refresh tokens, logout/revocation, email verification,
password reset, rate limiting, frontend, multi-tenancy (the constitution's
exclusions that stay); partial update (no PATCH — PUT is full
replacement); timestamps in payloads (hermetic minimalism — no
wall-clock-derived values in responses); admin listing or creation routes;
any second API version (the kept `/v1` mount is the only one).
