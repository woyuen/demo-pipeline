# Local development

## Local development

Runtime configuration comes from the environment at start time: `PORT`
selects the TCP port (default `3000`) and `NODE_ENV` is echoed for logging
(default `development`). Start and probe the service:

```sh
pnpm build
pnpm serve
curl -i http://127.0.0.1:3000/health
```

`pnpm serve` fails if `dist/` is missing; run `pnpm build` first. For local
development with restart on file change, run `pnpm start` instead — it serves
the TypeScript sources directly and never needs `dist/`.

### Python gate development

The gate logic under `ci/common/gates/` is Python, tested with pytest and linted with
ruff (all exact-pinned in `requirements.txt`, alongside the PyYAML the Semgrep
rule-set filter parses with). The local interpreter is
mise-pinned to the same 3.13 minor the CI gate jobs run in `PYTHON_IMAGE`
(`ci/common/tools/tool-images.env`), and the dev tooling lives in a gitignored project
virtualenv. Bootstrap it once:

```sh
mise install python
mise exec -- python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Then run the gate tests and the Python lint through the pinned command
surface (`pnpm test:py`, and `pnpm lint` for Biome plus ruff). `mise exec --
python --version` prints the pinned minor. Re-running the `pip install` step
applies a refreshed `requirements.txt` pin to an existing virtualenv.

### Local pipeline emulation

Before pushing, the adapters themselves are exercisable locally — the needs
graph, the contract transport, and the unchanged committed wrappers run with
the same tools the pipeline jobs run:

```sh
pnpm ci:local [jobs…]    # GitLab: gitlab-ci-local over .gitlab-ci.yml + ci/gitlab/
```

With no argument every job runs; job names select a subset (they are passed
through to the emulator untouched). The entry is a thin, policy-free
wrapper (`ci/gitlab/local-gitlab.sh`): it guards its prerequisites fail-closed —
the container runtime reachable, the pinned emulator resolvable through
mise, its emulation image present in `ci/common/tools/tool-images.env` — naming what is
missing, then composes the emulator invocation and propagates its exit
code. A failing emulated job fails the entry. No digest literal appears in
any wrapper or package script; the emulation image (`LOCAL_REGISTRY_IMAGE`)
is pinned in the same single file and refreshed by the same
["Refreshing a pinned image digest"](pins.md#refreshing-a-pinned-image-digest)
procedure. The git hooks never invoke an emulator: the pre-commit and
pre-push gates keep running through `ci/common/gates/local.py`. The GitHub adapter
has no local emulator: its structure is enforced by the hermetic wiring
suite, and its platform facts are proven on real runs.

#### The GitLab entry

**Fidelity boundary — what a local run proves and what it does not.** A
local run exercises the adapter's _structure_: the `needs:` graph, the
contract transport (dotenv artifacts consumed as data), the unchanged
committed wrappers (`ci/common/wrappers/run-*.sh` byte for byte), and fail-closed behavior.
It never proves the platform's measured behavior: the runner's privilege and
uid accommodations, the file-command permissions, the cache semantics, and
the job token's real permissions are facts of real provider runs.

`pnpm ci:local` needs docker and the mise-provisioned pins (`mise install`
provisions `gitlab-ci-local` and a static `rsync`). The wrapper starts the
pinned `LOCAL_REGISTRY_IMAGE` on `127.0.0.1:5000` under a fixed container
name, exports `CI_REGISTRY=127.0.0.1:5000` and dummy credentials (composed
at run time, committed nowhere) into the emulated job environment, stops the
container when the run ends, and fails closed naming port 5000 if it is
already in use. The committed `ci/common/wrappers/run-docker-build.sh` runs unchanged: the
image is built and staged into the local registry exactly as the job does it
in CI. The emulator's state (the synced build and artifact directories)
lives in the CI state home (`ci/cache/gitlab-ci-local`, the `--state-dir`
the entry passes) — the repository root carries no tool state.

Measured on the first local run (2026-12-08, gitlab-ci-local 4.77.1,
pinned images as committed):

- `gitlab-ci-local` syncs tracked files into its isolated build directories
  with `rsync` on the host (dying with `rsync: command not found` without
  it). No aqua/mise backend carries rsync, so a checksum-pinned static
  binary (perryflynn/static-binaries, sha256 recorded in `mise.toml`)
  supplies it.
- The emulator's job container runs with `--privileged`: buildah's
  user-namespace setup is otherwise refused
  (`unshare(CLONE_NEWUSER): Operation not permitted`); the real runner's
  privilege configuration is the platform fact a local run never claims.
- The job container runs on the host network (`--network host`): its own
  `127.0.0.1` is not the host's, so the loopback registry is otherwise
  unreachable from the build job.
- The registry is plain HTTP on the loopback interface; buildah refuses it
  by default, and the pinned buildah image does not honor the
  `CONTAINERS_REGISTRIES_CONF`/`REGISTRIES_CONF` environment overrides
  (measured: the containers stack loads only
  `/etc/containers/registries.conf`), so the wrapper mounts a generated
  insecure-registries conf there, read-only, in every emulated job. The
  conf is v2 format — the containers stack rejects
  v1 (measured: "registries.conf must be in v2 format but is in v1"). It is
  a generated host temporary file — committed nowhere, outlived by nothing.
- The emulator injects a dotenv report's variables into the downloading
  jobs but materializes no report file (measured 2026-12-10, 4.77.1; the
  platform delivers both) — which is why the `grype-db` job also carries
  its verification contract under `artifacts:paths`: the file is what the
  two consuming preparations read fail-closed, and without the paths
  entry the emulated `sca-prepare` and `supply-chain-vex-prepare` named
  the missing contract.
- The promotion tool refuses a plain-HTTP registry (measured 2026-12-10:
  regctl pings over HTTPS and dies with "server gave HTTP response to
  HTTPS client") — the buildah insecure-registries conf's regctl twin.
  The local entry passes `CI_REGISTRY_TLS_DISABLED=true` and the wrapper
  configures the endpoint before its login; the platform sets no such
  variable, so the platform's HTTPS registries keep the default
  transport. The credentials still land only in the job's ephemeral
  regctl configuration.

gitlab-ci-local's own output, verbatim and expected (not silenced): it warns
about overriding the predefined variables `CI_REGISTRY,CI_REGISTRY_IMAGE`
("Avoid overriding predefined variables … [CI_REGISTRY,CI_REGISTRY_IMAGE] as
it can cause the pipeline to behave unexpectedly") — the local entry
provides exactly what the pipeline provides per job in CI — and notes it
"Unable to retrieve default remote branch, falling back to `main`" when the
checkout has no remote. Notably, this gcl version emitted no unsupported-key
warning for `workflow: auto_cancel` (the design's open question — measured
silent).

## Migrations

Schema changes are ordered, forward-only SQL files in `migrations/`:

- **Naming**: `NNNN_description.sql` with a zero-padded numeric prefix
  (`0001_init.sql`); migrations apply in ascending order of that prefix.
- **Forward-only**: never edit or delete an applied migration. To change the
  schema, add a new file with a higher prefix.
- **Tracking**: the `schema_migrations` table records each applied file name
  once with the application timestamp; re-running the command is idempotent.
  `0001_init.sql` creates the tracking table itself.
- **Command**: `pnpm db:migrate` runs the compiled runner and requires
  `DATABASE_PATH` (path to the SQLite file) from the environment; it prints
  how many migrations were applied.

Three-step example:

```sh
# 1. Add a migration file (never edit an older one).
cat > migrations/0002_example.sql <<'SQL'
CREATE TABLE example (
  id INTEGER PRIMARY KEY
);
SQL

# 2. Apply it.
DATABASE_PATH=/tmp/example.db pnpm db:migrate   # -> 1 applied

# 3. Re-run: nothing is applied twice.
DATABASE_PATH=/tmp/example.db pnpm db:migrate   # -> 0 applied
```
