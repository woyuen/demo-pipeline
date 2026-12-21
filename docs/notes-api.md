# The notes API: local run

## Running the API locally

The app reads its configuration from the environment at start and refuses to
boot — naming each missing or weak input — when a required value is absent or
too weak — no usable default is ever built in, and the values come from the
environment (or a gitignored `.env` file the pnpm scripts load automatically):

| Variable         | Meaning                                                        |
| ---------------- | -------------------------------------------------------------- |
| `TOKEN_SECRET`   | Secret for the HMAC-SHA-256 tokens; at least 32 characters     |
| `HASH_ALGORITHM` | Optional; defaults to `argon2id`. Values: `argon2id`, `bcrypt` |
| `DATABASE_PATH`  | Path to the SQLite database file                               |
| `PORT`           | Optional; defaults to 3000                                     |

Copy `.env.example` to `.env`, replace its `TO_REPLACED` placeholder, and the
pnpm scripts load it automatically (`node --env-file-if-exists`) — no dotenv
library needed, the Node runtime ships the support. `.env` is gitignored and
must never be committed. Generate the secret yourself and never commit a real
value — the snippet below is a placeholder generator, not a credential:

```sh
openssl rand -hex 32   # placeholder material; keep it out of the repository
```

Then build, migrate, and serve — **migration is explicit and separated from
the boot** (user decision): `pnpm db:migrate` brings the database current,
and the server never applies migrations itself. At boot it only _checks_ the
schema, read-only, and refuses to start — naming the pending files — until
the migration script has run:

```sh
pnpm build
DATABASE_PATH=./demo.db TOKEN_SECRET="<32+-character secret>" pnpm db:migrate

DATABASE_PATH=./demo.db TOKEN_SECRET="<32+-character secret>" pnpm serve
```

Starting the server on a database the script has not migrated fails with, for
example: `database schema is behind: 0001_init.sql, 0002_private_notes.sql not
applied — run pnpm db:migrate first`.

### The eight `/v1` routes

Every error response carries the machine-readable body
`{"error": {"code": <CODE>, "message": <text>, "details": [...]?}}` — one code
per status family. Passwords are 8 to 72 bytes, note content 1 to 10 000
characters; no password or hash material ever appears in a response or a log
line.

| Route                        | Access               | Codes                                                                                                      |
| ---------------------------- | -------------------- | ---------------------------------------------------------------------------------------------------------- |
| `POST /v1/auth/register`     | public               | 201, 400 `VALIDATION_ERROR`, 409 `CONFLICT` (duplicate email)                                              |
| `POST /v1/auth/login`        | public               | 200, 400 `VALIDATION_ERROR`, 401 `UNAUTHENTICATED` (identical for unknown email and wrong password)        |
| `GET /v1/notes`              | bearer token         | 200 (the caller's notes only), 401                                                                         |
| `POST /v1/notes`             | bearer token         | 201, 400, 401                                                                                              |
| `GET /v1/notes/:id`          | bearer token (owner) | 200, 401, 404 (also for another user's note — indistinguishable from a nonexistent id)                     |
| `PUT /v1/notes/:id`          | bearer token (owner) | 200, 400, 401, 404 (also foreign owner); `PATCH` answers 405 `METHOD_NOT_ALLOWED`                          |
| `DELETE /v1/notes/:id`       | bearer token (owner) | 204, 401, 404 (also foreign owner)                                                                         |
| `DELETE /v1/admin/users/:id` | bearer token (admin) | 204 (the deleted user's notes cascade), 401, 403 (non-admin, or an admin targeting their own account), 404 |

## Health contract

The API exposes `GET /health` without authentication:

- HTTP `200` with exactly the body `{"status":"ok"}` when the process is ready
  to serve traffic;
- HTTP `503` with exactly the body `{"status":"unavailable"}` when it is not,
  so orchestrators can distinguish "not ready" from "not running";
- `Content-Type: application/json`, and the body carries exactly one key —
  no configuration, hostnames, or versions.

## Container image

The production image is multi-stage and digest-pinned end to end: dependencies
are installed and the artifact compiled in a pinned
`node:26.13.1-bookworm-slim` build stage, and the runtime is a pinned distroless
`gcr.io/distroless/nodejs26-debian13:nonroot` image — no shell, no package
manager, running as uid `1000:1000`.

```sh
docker build -t demo-pipeline:bootstrap .
docker run --rm -p 127.0.0.1:3000:3000 demo-pipeline:bootstrap
curl -i http://127.0.0.1:3000/health
```

Runtime configuration is read from the environment at start, so pass it to the
container: `docker run -e PORT=3000 -e NODE_ENV=production …`.

Distroless constraints to know before debugging:

- The image entrypoint is `/nodejs/bin/node`; `docker run <img> <script>` runs
  the script with Node, and there is no shell to exec into (`sh`, `npm`, and
  `pnpm` do not exist in the runtime image).
- The container health check is the compiled probe:
  `HEALTHCHECK CMD ["/nodejs/bin/node", "dist/healthcheck.js"]`, which exits 0
  only on HTTP 200 from `GET /health` and never prints environment values.
- Debugging relies on `docker logs` (the startup line and uncaught errors) or
  an ephemeral debug container attached to the running one.
