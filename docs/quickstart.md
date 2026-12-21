# Verify it yourself in five minutes

Everything below runs from the pinned `pnpm` scripts — the repository's only
command surface, identical locally and in CI (no raw tool invocation appears
in any page). Every credential in the commands is a `<placeholder>` you
generate yourself; nothing real is committed, defaulted, or printed.

## 1. The command surface

| Command              | Behavior                                                  |
| -------------------- | --------------------------------------------------------- |
| `pnpm lint`          | Biome check: format verification plus lint rules          |
| `pnpm typecheck`     | TypeScript strict check; emits nothing                    |
| `pnpm test`          | Vitest run; hermetic (offline, in-process, no listener)   |
| `pnpm test:py`       | pytest run over `ci/common/gates/tests/` (the gate logic) |
| `pnpm build`         | Compiles the production artifact into `dist/`             |
| `pnpm start`         | Development watch server running the TypeScript sources   |
| `pnpm serve`         | Runs the built artifact (`node dist/server.js`)           |
| `pnpm db:migrate`    | Applies the ordered SQL migrations to `$DATABASE_PATH`    |
| `pnpm hooks:install` | Installs the lefthook git hooks (once per clone)          |
| `pnpm ci:local`      | Emulates the GitLab pipeline locally (docker + mise pins) |

`pnpm format` writes formatting instead of only checking it. The hooks and
their scanners are described in [commands.md](commands.md); the emulation
entry's fidelity boundary is in [local-development.md](local-development.md).

## 2. Run the API (three commands)

The server refuses to boot naming any missing or weak input — no usable
default is ever built in. Generate placeholder material yourself and keep it
out of the repository:

```sh
openssl rand -hex 32   # placeholder material; keep it out of the repository
```

```sh
pnpm build
DATABASE_PATH=./demo.db TOKEN_SECRET="<32+-character secret>" pnpm db:migrate
DATABASE_PATH=./demo.db TOKEN_SECRET="<32+-character secret>" pnpm serve
```

The full configuration table (including the optional `HASH_ALGORITHM`,
`argon2id` by default) is in [notes-api.md](notes-api.md).

## 3. Register, log in, and try to read someone else's note

Three shells against `http://127.0.0.1:3000` — two users, one attempt at a
cross-user read. The response shapes are the ones the routes return.

**User A registers and logs in** (placeholders: pick your own emails and
passwords; passwords are 8–72 bytes):

```sh
curl -s -X POST http://127.0.0.1:3000/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"<user-a@example.invalid>","password":"<8+ characters>"}'
# 201 -> {"id":1,"email":"<user-a@example.invalid>"}

curl -s -X POST http://127.0.0.1:3000/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"<user-a@example.invalid>","password":"<8+ characters>"}'
# 200 -> {"token":"<A's one-hour JWT>"} — copy it into $TOKEN_A
TOKEN_A="<A's one-hour JWT>"
```

**User A writes a note:**

```sh
curl -s -X POST http://127.0.0.1:3000/v1/notes \
  -H 'Content-Type: application/json' -H "Authorization: Bearer $TOKEN_A" \
  -d '{"content":"<A's private note>"}'
# 201 -> {"id":1,"content":"<A's private note>"}
```

**User B registers and logs in the same way**, into `$TOKEN_B`.

**User B attempts to read A's note — the IDOR attempt:**

```sh
curl -s -i http://127.0.0.1:3000/v1/notes/1 -H "Authorization: Bearer $TOKEN_B"
# 404 -> {"error":{"code":"NOT_FOUND","message":"..."}}
```

The note exists, and B is fully authenticated — the answer is still `404`,
indistinguishable from a nonexistent id. The owner is resolved from the
token's account only; the id in the URL is never trusted. Attempting it
without a token answers `401`. That one `404` is the broken-access-control
behavior the product exists to demonstrate; the same posture guards
`PUT`, `DELETE`, and the admin route (a non-admin's `DELETE
/v1/admin/users/:id` answers `403`).

```mermaid
sequenceDiagram
    autonumber
    participant A as user A
    participant B as user B
    participant API as notes API
    A->>API: POST /v1/auth/register
    API-->>A: 201
    A->>API: POST /v1/auth/login
    API-->>A: 200 with a one-hour token
    A->>API: POST /v1/notes
    API-->>A: 201, note id 1
    B->>API: POST /v1/auth/register then login
    API-->>B: 200 with B's own token
    B->>API: GET /v1/notes/1 with B's token
    API-->>B: 404 - the note exists, B may not see it
    B->>API: GET /v1/notes/1 without a token
    API-->>B: 401
```

## 4. Watch the pipeline without pushing

```sh
pnpm ci:local [jobs…]    # GitLab: gitlab-ci-local over .gitlab-ci.yml + ci/gitlab/
```

With no argument every job runs; job names select a subset. The entry is a
thin, policy-free wrapper: it guards its prerequisites fail-closed (docker
reachable, the pinned emulator resolvable through mise, the emulation image
present in `ci/common/tools/tool-images.env`), starts the pinned local
registry on `127.0.0.1:5000`, and propagates the emulator's exit code. What
a local run proves — and what it never claims — is the fidelity boundary in
[local-development.md](local-development.md). The GitHub adapter has no
local emulator: its structure is enforced by the hermetic wiring suite
(`pnpm test:py`), and its platform facts are proven on real runs.

The deliberate bad samples each gate was proven against — the fastest way to
see a gate fail before you trust it — are in
[watch-it-fail.md](watch-it-fail.md).
