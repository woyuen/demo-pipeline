# Design

## Context

See `proposal.md` — Why, and `specs/build-toolchain/spec.md` — Requirements.
The existing state this design builds on:

- Provider-agnostic gates already exist and are already exercised by the local
  hooks (`lefthook.yml`): `ci/secrets.sh`, `ci/sast.sh`, `ci/lib.sh`,
  `ci/baseline-commit.sh`, `ci/check-digests.sh`, plus the single image-identity
  file `ci/tool-images.env` (`SEMGREP_IMAGE`, `KINGFISHER_IMAGE`) and the
  pinned Semgrep rules revision `ci/semgrep-rules.list`.
- The pnpm command surface (`lint`, `typecheck`, `test`, `build`, `start`,
  `serve`) is the only supported interface; the context forbids calling the
  underlying tools directly from CI.
- The pinned, stack-wide versions are: Node.js `26.13.1` (`.nvmrc`, `engines`),
  pnpm `12.21.0` (`packageManager`), TypeScript `7.0.2`, Biome `2.6.8`,
  Vitest `5.1.1`, Semgrep `1.187.0`, Kingfisher `2.6.0`. Scanner images are
  pinned tag+digest in `ci/tool-images.env`; the Semgrep rules commit is
  `311ca4e9ba59d700624539bf658e3d29b134ee77`.
- No pipeline file exists yet.

## Goals / Non-Goals

**Goals**

- One `.gitlab-ci.yml` that schedules the implemented gates and lays out the
  deferred stages in their final position, with zero gate logic in the YAML.
- Preserve exact local/CI parity for the gate commands and the pinned images.

**Non-Goals (design-level)**

- No implementation of the deferred security tools (Trivy, Syft, ZAP, Cosign),
  no OIDC id_token exchange, no registry push in this change.
- No provider-agnostic wrapper scripts are introduced for lint/build/test:
  those are already `pnpm` scripts and the YAML calls them directly.

## Decisions

### D1. Thin adapter, images defined once

Each job body is a single command: a `pnpm` script or a `ci/` script. Every
image reference is a variable (`$NODE_IMAGE`, `$SEMGREP_IMAGE`,
`$KINGFISHER_IMAGE`) defined once in the root `variables:` block, whose values
are the digest-pinned references from `ci/tool-images.env`; modules reference
the variables (DRY, one place to bump). A `check-digests` job still runs
`ci/check-digests.sh` over `ci/tool-images.env` and the Dockerfile.

*Alternative rejected:* a `before_script` that sources `tool-images.env` and
exports the image — GitLab resolves `image:` before any script runs, so it
cannot consume a runtime variable; `variables:` is the supported mechanism.

### D2. Baseline via `ci/baseline-commit.sh`

The secrets and SAST jobs call `BASELINE_COMMIT="$(ci/baseline-commit.sh)"
ci/secrets.sh` / `ci/sast.sh`. The script returns `CI_MERGE_REQUEST_DIFF_BASE_SHA`
on MR pipelines, the `origin/main` merge-base otherwise, and prints nothing
(full scan) when neither resolves. It never emits an all-zero SHA, so no extra
guard is added; the adapter does not pass `CI_COMMIT_BEFORE_SHA` directly.

*Alternative rejected:* passing `CI_COMMIT_BEFORE_SHA` in YAML — it is
all-zero on first pushes and needs an inline guard, duplicating logic the
script already owns.

*Depth note:* branch pipelines on a shallow clone may fail the merge-base and
fall back to a full scan. This is correct and safe (it scans more, never
less); making branch baselines precise is deferred with the rest of the
optimizations.

### D3. Deferred jobs are never scheduled

Deferred jobs are declared with their final stage/name plus a YAML comment
naming the future artifact, and a rule that never matches (e.g.
`rules: [{ when: never }]` at job level, or a single `.deferred` template whose
`rules` are never satisfied). They are visible in the file (structure is fixed
early) but inert (no red pipeline). Their tool images are **not** added to
`ci/tool-images.env` in this change, so `ci/check-digests.sh` stays green.

*Alternative rejected:* `allow_failure: true` placeholders that run and always
fail — trains reviewers to ignore red, and violates "gates must fail closed."

### D4. Artifacts: reports on pass and fail

The secrets and SAST jobs declare `artifacts: paths: [reports/kingfisher.sarif]`
/ `[reports/semgrep.sarif]` with `when: always`, so evidence survives a
failing gate. `reports/` is already gitignored; artifacts are the pipeline
channel.

### D5. Parity of images local vs CI

Locally, hooks run the mise-pinned binaries (`semgrep 1.187.0`,
`kingfisher 2.6.0` in `mise.toml`) under `mise exec --`. CI runs the
digest-pinned images (`semgrep/semgrep:1.187.0@sha256:0c8d…`,
`ghcr.io/mongodb/kingfisher:2.6.0@sha256:6752…`) from `ci/tool-images.env`.
Both are the same version; the digest is the single source for the CI side and
`ci/check-digests.sh` enforces it. A version bump updates `mise.toml`, the tag
in `tool-images.env`, and the resolved digest in one reviewable change, then
re-runs every gate it feeds.

### D6. OIDC trust flow — deferred, boundaries fixed now

The signing and registry stages (wave 3–4) will use GitLab OIDC id_tokens
exchanged for short-lived registry credentials, with issuer `gitlab.com`,
a fixed audience, and a subject claim narrowed to this project and its
protected default branch; a failed token exchange fails the job closed (never
falls back to long-lived credentials). This change does **not** implement it —
the `docker-build`/`supply-chain` jobs are inert placeholders (D3) — but the
stage positions and job names reserve the boundary so the OIDC design lands in
a later change without reshaping the pipeline.

### D7. Testing strategy for the adapter (hook / integration / e2e)

- **Hook (schema):** the `gitlab-ci-schema` pre-commit command runs
  `check-jsonschema --builtin-schema vendor.gitlab-ci` (pinned `0.39.0` in
  `mise.toml`, pipx backend) on staged `*gitlab-ci*.yml` files. It is hermetic
  (builtin schema, no network) and fails closed, naming the offending keys.
- **Integration:** the implemented gates keep their existing coverage. The
  provider-agnostic shell scripts (`ci/check-digests.sh`, the gate scripts)
  are covered by **shellspec** specs under `spec/` (pinned `0.28.1` in
  `mise.toml`, run with `pnpm test:shell`). The pipeline image-pinning rule is
  a repository-owned Semgrep rule in `ci/semgrep/`, exercised through
  `ci/sast.sh` (fail on a bare-tag sample, pass on the real pipeline) rather
  than a bespoke shell guard.
- **E2E:** a real pipeline run on the provider is the end-to-end test; it is
  not part of the hermetic suite and is verified in the repository's pipeline,
  per the rules requiring deterministic offline scenarios.

*Why this split:* the YAML has no runtime logic worth unit-testing beyond its
schema; a hand-written parser was rejected as fragile re-implementation of an
ecosystem tool. The schema hook proves the structure (`stages`, job keys,
`rules`/`cache`/`image` shapes) offline, the commands themselves are already
covered, and a real run proves the wiring.

## Risks / Trade-offs

- [Image literal drifts from `tool-images.env`] → D1 plus a `check-digests`
  job and an integration assertion that the YAML literals match the pinned
  file.
- [Shallow-checkout branch pipelines scan everything (slow)] → accepted: scans
  more, never less; D2 notes it; optimize later.
- [Deferred jobs rot / are forgotten] → each carries a TODO naming its future
  artifact; the spec requires the names.
- [Someone "fixes" a red pipeline by unreferencing a gate] → the spec and
  context forbid disabling a gate to get green; review enforces it.

## Migration Plan

1. Add `.gitlab-ci.yml` (real jobs + inert deferred jobs).
2. Add the `gitlab-ci-schema` pre-commit hook and the `check-jsonschema` pin.
3. Update `README.md` with the pipeline section and deferred stages.
4. Rollback is a single `git revert`: no data, schema, or product change.

## Open Questions

None that affect specs, approach, or tasks. Precise branch-baseline depth
(`GIT_DEPTH`) and the OIDC details are deferred with their stages.
