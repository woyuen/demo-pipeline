# Design

## Context

The promotion is the pipeline's trust root: one wrapper (`ci/run-docker-promote.sh`), skopeo calls (login on stdin into a job-local authfile, one registry-to-registry `skopeo copy` by digest, one `skopeo inspect` for the retained-digest check), hermetically tested with a skopeo stub (`test/gates/test_docker_promote.py`), hosted in both adapters as a `container:` job on the pinned `SKOPEO_IMAGE` with the entrypoint cleared. quay's `stable` stream rebuilt the `v1.25.1` tag and garbage-collected the previously pinned manifest twice in two days (2026-12-08, 2026-12-09 — the second incident measured on the secure workflow's first real runs). The installer pattern the pipeline already uses for the supply-chain tools (`ci/install-*.sh` over `ci/tool-versions.list` + `ci/lib.sh`'s release helpers) has two variants: release-checksums verification (grype, cosign, syft, cdxgen) and the committed-digest pin (`CYCLONEDX_CLI_SHA256`) for releases that publish no checksums sidecar. Measured for the replacement candidates: skopeo's GitHub releases publish no binaries at all (`assets: []` on v1.25.2); regctl (regclient) v0.12.0 publishes static release binaries with per-asset sigstore signatures and no checksums sidecar; the `ghcr.io/regclient/regctl:v0.12.0` image is shell-less (only `/regctl` in the filesystem — measured locally), so the committed wrapper cannot run inside it in either hosting form.

## Goals / Non-Goals

**Goals:**

- The promotion stops depending on any registry's manifest retention: the tool
  travels with the pipeline as a release binary whose integrity anchor is a
  digest committed by this repository.
- The promotion's behavioral contract is preserved exactly: the in-job
  evidence audit before the copy, by-digest addressing, the fresh-output
  digest check, and fail-closed everywhere.
- Both adapters change together and keep job-for-job parity with their
  templates.

**Non-Goals:**

- No change to any gate module, verdict, blocking policy, contract format, or
  the audited evidence set; no change to the registry mapping or the
  per-job credential model.
- No crane adoption; no sigstore/keyless verification of the regctl binary
  (the committed digest is the offline, operator-owned anchor — the same
  boundary both adapters document for signing); no skopeo retention.
- No change to the other stage jobs of either adapter, to the local
  emulation entries' logic, or to the check/build/package workflows' logic.

## Decisions

**D1 — The promotion tool is the regctl release binary, installed at job
start.** `ci/install-regctl.sh` (the twin of `ci/install-cyclonedx-cli.sh`):
`REGCTL_VERSION` and `REGCTL_SHA256` pinned in `ci/tool-versions.list`; the
release asset (`regctl-linux-amd64` from the regclient GitHub release) comes
from the project tarball cache when present and is verified against the
committed digest before anything is installed — fetched fresh digests are
never trusted (the digest is ours, not the release channel's); a missing or
failing verification fails closed, naming the tool. regctl is a static
binary: no apk packages to preinstall (verified at implementation; the
cyclonedx installer's `ensure_apk_packages` step has no counterpart here).
Rejected alternatives:
- *The regctl docker image, digest-pinned like skopeo was*: measured
  shell-less (`/regctl` only, no busybox/sh) — the committed wrapper cannot
  run inside it as a `container:` job or through the runtime fallback's
  `sh -c`; and a GHCR pin is another operator's retention policy, not the
  append-only guarantee of a GitHub release asset. The pin would be simpler
  to carry but reproduces the exact failure class this change removes.
- *Crane instead of regctl*: equivalent copy semantics, but regctl is
  purpose-built for registry operations, documents digest-preservation
  semantics explicitly, and publishes richer release metadata; the wrapper's
  retained-digest check maps directly onto `regctl manifest get`.
- *Keep skopeo + a pinned-digest liveness check*: keeps the fragile
  dependency (quay rebuilds version tags too — measured) and adds a job that
  exists only to watch it.

**D2 — The wrapper's registry calls swap to regctl with the same shape.**
`skopeo login --password-stdin --authfile` → `regctl auth login --user …
--pass-stdin` (the password reaches the tool on standard input and lands
only in a job-local config under the ephemeral temp directory — never an
argument, never a contract); `skopeo copy --src-authfile --dest-authfile
docker://staged docker://published` → `regctl image copy` (the single
registry-to-registry transfer, source addressed by digest); `skopeo inspect
--format {{.Digest}}` → `regctl manifest get` (the fresh-output check reads
the digest the registry retains for the promoted tag). Every guard, the
evidence audit, and the digest-equality fail-closed checks are unchanged;
the flags regctl 0.12.0 actually accepts are verified at implementation,
before the hermetic stub is frozen.

**D3 — Hosting: the pinned Alpine base through the runtime fallback, both
adapters.** The promotion jobs move from the `SKOPEO_IMAGE` container form
to the grype-db shape: the wrapper's shell on the runner, the pinned
`ALPINE_IMAGE` invoked through the container runtime in one chained
invocation (`ci/install-regctl.sh && ci/run-docker-promote.sh`), the
workspace read-only and only `reports/` (and the tarball cache) mounted
read-write over it. `ci/templates/secure.yml` and
`.github/workflows/secure.yml` change in lockstep; the root
`SKOPEO_IMAGE` variable leaves `.gitlab-ci.yml` and `SKOPEO_IMAGE` leaves
`ci/tool-images.env`.

**D4 — Verification: the promotion wrapper keeps its unit level; the
registry semantics are measured, not asserted.** The hermetic suite
(`test_docker_promote.py`) re-stubs the tool as regctl and keeps proving the
guards, the audit, and the fail-closed paths offline; the wiring suites
(`test_adapter_wiring.py`, `test_github_adapter_wiring.py`) re-freeze the
promotion's hosting data (fallback shape, chained installer, no container
image entry) with their mutation coverage. The digest-preservation fact —
the promotion's core measured claim — is re-measured on the local registry
trial (the README's format-trial flow: local registry, buildah staging
push, regctl promotion, retained-digest read) before landing, and the real
runs re-freeze the platform facts on both providers.

## Risks / Trade-offs

- [regctl's `image copy` may not preserve the manifest digest byte for
  byte] → measured on the local trial before anything lands; if it re-wrote
  the manifest the wrapper's digest-equality check would fail closed (the
  contract catches it), and the tool choice would be revisited — but
  regclient documents copy as identity-preserving, and the trial proves it
  on the same flow skopeo's fact was frozen with.
- [A regctl release version bump changes behavior] → the version bump is
  the explicit, reviewable change (README procedure), and the trial re-runs
  with it — the same discipline as the image digests.
- [The runner refuses the static binary or its musl/glibc linkage] →
  verified at implementation on the pinned Alpine base (the same check the
  other installers passed); the release publishes per-arch assets, so the
  arch map follows the existing installers' case statement.
- [The adapters' hosting change touches two measured files] → both suites'
  mutation coverage pins the new shape; the templates and the workflows
  change in lockstep in one commit.

## Migration Plan

The swap lands atomically: installer + version entries + wrapper rewrite +
hosting data in both adapters + suite updates in one change; the first real
run on each provider verifies the promotion end-to-end. Rollback: revert the
commit — the skopeo pin's digest is re-resolved per the documented refresh
procedure if quay has rebuilt since.

## Open Questions

None blocking. The trial measures regctl's flags, the digest preservation,
and the binary's Alpine compatibility; the first real runs freeze the rest.
