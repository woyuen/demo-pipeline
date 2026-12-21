# The repository map

Where everything lives, one line each — the who-does-what of the tree. The
one rule the layout enforces: gate logic lives in Python under
`ci/common/gates/`, execution lives in the thin wrappers, and the provider
YAML only wires them together.

| Path                           | What it is                                                                                                                                                                                  |
| ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/`                         | the product: the express app, its routes (`auth`, `notes`, `admin`), the data access, the token service and the hashers — TypeScript strict, ESM                                            |
| `src/http/`, `src/middleware/` | the request payload contracts (Zod) and the bearer-token gate                                                                                                                               |
| `migrations/`                  | the ordered, forward-only SQL schema                                                                                                                                                        |
| `Dockerfile`                   | the multi-stage production image (pinned node build stage, distroless runtime)                                                                                                              |
| `ci/common/gates/`             | the gate logic: stdlib-only Python — the preparations, the digest guard, adapter governance, the Semgrep rules builder; every preparation fails closed and writes its contract              |
| `ci/common/gates/tests/`       | the hermetic pytest suites (`pnpm test:py`) — gate behavior, adapter wiring parity, artifact classification                                                                                 |
| `ci/common/wrappers/`          | the thin execution wrappers (`run-*.sh`: word-split the contract's argv, run the tool, map the exit code) plus the local script helpers (`lint-py.sh`, `test-py.sh`)                        |
| `ci/common/tools/`             | the installers and their pins: `tool-images.env` (the single digest source), `tool-versions.list` (version + committed sha256), `lib.sh` (the fail-closed verification)                     |
| `ci/common/semgrep/`           | the Semgrep rules configuration and the pipeline-images rule                                                                                                                                |
| `ci/gitlab/`                   | the GitLab adapter's job modules, included by `.gitlab-ci.yml`                                                                                                                              |
| `.github/workflows/`           | the GitHub adapter: `ci.yml` (the caller) and the two reusable clusters                                                                                                                     |
| `.github/actions/`             | the four policy-free composites (`node-setup`, `image-run`, `publish`, `fetch`)                                                                                                             |
| `.github/scripts/`             | the contract loader (`load-contract.sh`) and the transient prune wrapper                                                                                                                    |
| `vex/openvex.json`             | the committed OpenVEX statements in force for this build                                                                                                                                    |
| `reports/`                     | the evidence the pipeline writes locally (gitignored; in CI it is the published artifacts)                                                                                                  |
| `ci/cache/`                    | the shared runtime caches — the Grype database, the release tarballs, the Semgrep rules (gitignored)                                                                                        |
| `openspec/`                    | the OpenSpec planning and [`changes/archive/`](../openspec/changes/archive/) — the dated changes; the archive _is_ this repository's changelog                                              |
| root files                     | `package.json` (the only command surface), `AGENTS.md` (the maintainer rules), `CONTRIBUTING.md` (the contributor path), `lefthook.yml` (the hooks), `mise.toml` (the pinned local tooling) |

The reading order for everything around this map is the
[table of contents](README.md).
