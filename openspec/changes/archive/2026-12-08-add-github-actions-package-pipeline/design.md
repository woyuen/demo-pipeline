# Design

## Context

See proposal.md (Why). The check and build ports established the GitHub
adapter's patterns: literal digest-pinned images (the platform rejects the
`env` context in `container.image`), contracts and evidence as named
artifacts loaded as data, per-workflow concurrency, and a hermetic wiring
suite enforcing it all. The GitLab package template
(`ci/templates/package.yml`) is a single merged-trivial-pair job:
`docker-build` runs the committed `ci/run-docker-build.sh`, which guards
its four registry variables fail-closed, builds with buildah (vfs, chroot),
pushes `:staging`, and records the registry-retained digest. The local
emulation capability (the `add-local-pipeline-emulation` change) lets the
new workflow be exercised before the push; the platform facts then freeze
on the first real run.

## Goals / Non-Goals

**Goals:**

- The package stage on GitHub, job-for-job with the GitLab template, the
  committed build wrapper byte for byte.
- A registry target and credential that keep the no-long-lived-credential
  rule true on a second provider: the platform's own registry, reached with
  the per-job workflow token.
- The digest evidence published even on failure, in the artifact-plus-loader
  form the future `secure` port consumes.

**Non-Goals:**

- No OIDC and no keyless signing on GitHub — the same boundary the GitLab
  side documents: the registry token endpoint authenticates HTTP Basic
  credentials only, so no token exchange is attempted anywhere; when
  authentication fails (a fork's read-only token), the job fails closed at
  the login, exactly like any missing credential.
- No change to the build wrapper, any gate module, the GitLab adapter, or
  the local Semgrep and Kingfisher parity (unchanged: mise pins at the CI
  versions, and the emulation runs the CI images themselves).
- No `secure` stage on GitHub, no repository secret, no new pin.

## Decisions

**D1 — One workflow per stage: `package.yml`.** The convention the first
two ports set (one workflow per GitLab stage) keeps parity legible and the
wiring suite's descriptors one-to-one; a third per-ref concurrency group
inherits the already-documented deviation (GitHub cancels per workflow,
GitLab cancels the pipeline). Rejected: folding `docker-build` into
`build.yml` (two GitLab stages in one parity pair — the suite's
template-per-workflow contract blurs, and the stage boundary the README
documents disappears).

**D2 — Registry target: ghcr.io with the per-job workflow token.** The
GitHub twin of GitLab's platform-minted `CI_REGISTRY_USER` /
`CI_REGISTRY_PASSWORD`: minted for the job, revoked at job end, never
stored. The job's env maps `CI_REGISTRY=ghcr.io`,
`CI_REGISTRY_USER` from the actor, and `CI_REGISTRY_PASSWORD` from the
per-job token; the wrapper's guards and stdin-password path run unchanged.
`permissions: contents: read, packages: write` at the **job** level only.
Rejected: pushing to the GitLab Container Registry from GitHub (needs a
stored PAT — contradicts the no-long-lived-credentials rule the whole
pipeline is built on); a fine-grained PAT as a repository secret (same
defect); OIDC exchange (Non-Goals above).

**D3 — `CI_REGISTRY_IMAGE` is the literal lowercase ghcr path.** ghcr
refuses uppercase image paths; the adapters' established style is literal
identities (the pinned images are literals), the repository's own path is
lowercase, and a rename is an explicit reviewable change. Rejected:
`${{ github.repository }}` inline (can be uppercase — the push fails — and
it is a computed value in the env mapping, which the adapter contract
forbids); a lowercase-filter step (computed assignment, worse, and it puts
adapter logic in a step the suite cannot check declaratively).

**D4 — Hosting: the `container:` form first, the measured fallback second.**
The GitLab job runs as the job container of a docker-executor runner —
unprivileged, vfs storage, chroot isolation — and that nesting shape is
what a GitHub `container:` job is too, so the pinned buildah image with the
same two variables (`STORAGE_DRIVER: vfs`, `BUILDAH_ISOLATION: chroot`) is
the first candidate. If the first real run shows nested buildah failing on
the GitHub runner, the documented fallback is the runner-side invocation of
the same pinned image through the container runtime (the grype-db/sast
shape, with the storage roots scoped under the workspace), measured and
frozen verbatim in comments like every platform fact so far. Either way the
wrapper is untouched.

Measured outcome (2026-12-08): the `container:` form is dead — the
runner's Docker confinement refuses buildah's user-namespace setup inside
the job container (`unshare(CLONE_NEWUSER): Operation not permitted`),
reproduced locally in a plain `docker run` of the same image. The fallback
stands, in its measured shape: the pinned image through the container
runtime on the runner, entrypoint cleared, the workspace read-only and only
`reports/` read-write over it, and the measured accommodation — the pair
`--security-opt seccomp=unconfined` + `--security-opt apparmor=unconfined`
(`seccomp=unconfined` alone is still refused; the pair measured locally,
then confirmed green by the real run: build, login and push to ghcr.io all
succeeded, no one-time package setting needed).

**D5 — Digest handoff: named artifacts plus the loader.**
`reports/image-digest.txt` and `reports/image.env` upload with
`if: always()` under the same pinned `upload-artifact` SHA the other
workflows use; the dotenv is data, never sourced, and the future
`secure`-stage port downloads it by name and loads it with the committed
`ci/load-contract.sh` — the identical transport the contracts already use.
The workflow needs no `download-artifact` or `cache` step of its own.

**D6 — Wiring suite: one more descriptor, one new check shape.** The
parameterized core gains the (package.yml, package template, `docker-build`)
descriptor. Beyond the standing checks (parity, single command, pinned-image
parity, concurrency, no-secret context), the suite learns the one permitted
job-scoped write: `packages: write` is valid on `docker-build` alone, and
any other job granting it fails the suite — the non-conforming-mutation
coverage rides along. The Semgrep image-pinning rule and the lefthook schema
check already glob `.github/workflows/*.yml` and cover `package.yml` for
free. The workflow's action pins are the same resolved SHAs the other two
workflows carry (checkout, upload-artifact), refreshed by the documented
procedure.

**D7 — The cleanup rides along.** The build workflow's `grype-db` job still
carries its "temporary wiring diagnostic" step, whose own comment retires it
once the real runs proved the handoff — proven by the
`fix-grype-db-cache-handoff` change. Removing it belongs to this change
because it is the next change to touch the GitHub adapter files.

**D8 — Verification levels.** No product code changes, so the unit /
integration / e2e split is untouched. This change's tests are: the hermetic
wiring suite (static structure is the contract, so static parsing is the
right level — offline, deterministic), the local emulation run
(`pnpm ci:local:gh docker-build`, exercised once the workflow file exists),
and one real run that freezes the D4 hosting form and the fork-PR behavior
as measured comments — the same three-step verification the check and build
ports used.

Amendment (measured 2026-12-08, user decision): the emulation leg cannot
run this job — act 0.2.99 fails to create the job container before any
step (the pinned buildah image declares no `CMD`; act creates `container:`
job containers with a fixed entrypoint and no command), on top of the
standing limitation that every JavaScript step fails act's embedded input
validation, and with no delivery path for the registry variables into a
`container:` job (`--container-options` is ignored there; the workflow env
pins ghcr.io per D3). The real run is the proof.

## Risks / Trade-offs

- [Nested buildah may fail on the GitHub runner] → the D4 fallback is
  pre-designed, the wrapper is untouched either way, and the measured form
  is frozen in comments like every platform fact so far.
- [The first ghcr push may need the package to pre-exist or org settings to
  allow it] → a first-run operator fact; if the push is refused the job
  fails closed and the README gains the one operator line, like the
  GitLab-side project settings already documented.
- [A fork PR shows a red `docker-build` job] → the documented consequence of
  fail-closed fork safety; the fork's check and build workflows are
  unaffected, and no secret ever reaches it.

## Migration Plan

Additive (one new workflow, one suite descriptor, README) plus one step
deletion in `build.yml`. Rollback: delete `package.yml` and the descriptor;
nothing else consumes them yet (the `secure` port is the future consumer).

## Open Questions

Deferrable to the first real run, none of them changes the specs or the
task breakdown: which D4 hosting form the runner actually accepts; whether
ghcr requires any one-time package setting on the repository.
