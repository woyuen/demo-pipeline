# Design

## Context

The pipeline already declares the production image (`Dockerfile`: multi-stage,
digest-pinned `ARG` base images, distroless runtime, non-root uid 1000) and runs
an IaC scan over it, but the `package` and `secure` stages hold only inert
placeholders in `ci/templates/deferred.yml`. The patterns this change must
follow are fixed:

- Gate logic is provider-agnostic POSIX shell under `ci/`, tested by ShellSpec
  under `spec/` with stub binaries on `PATH`; the GitLab adapter only wires a
  job to one script call.
- Every tool image is an immutable `tag@sha256` identity in
  `ci/tool-images.env`, declared once in the root `variables:` block as `$VAR`,
  required by `ci/check-digests.sh` and enforced by the repository Semgrep rule
  on pipeline `image:` lines.
- Reports and evidence go under `reports/` (gitignored) and are published with
  `artifacts: { when: always }`.
- Trivy already owns the blocking policy (`TRIVY_BLOCKING_SEVERITY`, `.trivyignore`,
  VEX justification, three-pass verdict/JSON/SARIF) in `ci/lib.sh`.

Facts measured on the pinned tools during the format trial (see the README,
"Image artifact format") that shape the decisions:

- buildah builds OCI/Docker images from a Dockerfile in userspace
  (`buildah build`) and has no daemon. The GitLab documentation recommends it
  as the non-privileged alternative to Docker-in-Docker, with
  `STORAGE_DRIVER=vfs` because buildah cannot stack overlayfs on an overlayfs
  job root.
- buildah normalizes the image manifest on every copy: the storage-record
  digest (`buildah inspect --format '{{.FromImageDigest}}'`), the digest of an
  exported Docker archive, and the digest the registry retains are three
  different values. The only authoritative identity is what the registry
  retains, which `buildah push --digestfile` reports and a registry HEAD
  confirms (measured equal).
- `buildah push` supports `--digestfile <path>`: after copying the image it
  writes the digest of the resulting image — the digest the registry retained —
  to the file (measured against a live registry's `Docker-Content-Digest`).
- buildah exposes no local reader for a remote digest (`buildah inspect`
  rejects the `docker://` transport; skopeo is absent from the pinned image),
  so `--digestfile` is the only in-job mechanism.
- The GitLab Container Registry authenticates through `POST /jwt/auth`, which
  accepts HTTP Basic credentials: the per-job `CI_REGISTRY_USER` /
  `CI_REGISTRY_PASSWORD` pair, `CI_JOB_TOKEN`, or an access/deploy token. It
  does not accept a CI OIDC id_token.
- Trivy reads registry credentials from its documented `TRIVY_USERNAME` /
  `TRIVY_PASSWORD` environment variables and can scan a remote image reference
  (`trivy image <registry/path>@sha256:<digest>`) with the prefetched database
  (`--cache-dir`, `--skip-db-update`).
- Artifacts are the supported mechanism for passing small results (the digest
  files) between jobs of one pipeline; they are stored by the GitLab instance
  and `dependencies:` lets a job choose which artifacts it receives.

## Goals / Non-Goals

**Goals:**

- The ordered guarantee "stage → scan → promote": the published reference
  (`<registry image path>:<commit SHA>`) is created only by a job that runs
  after the container scan passed, and it publishes exactly the manifest the
  scan consumed, addressed by digest at every step after the staging push.
- Three thin scripts — `ci/docker-build.sh` (build + stage + digest),
  `ci/container-scan.sh` (scan by digest from the registry),
  `ci/docker-promote.sh` (promote the scanned digest to the commit tag) — each
  testable offline against stub binaries and failing closed.
- One pinned buildah identity in `ci/tool-images.env`, guarded like every
  other; `container-scan` reuses the already pinned `TRIVY_IMAGE`.

**Non-Goals:**

- No DAST, no SBOM/VEX/attestation/signature: `dast` and `supply-chain` stay
  inert and consume a digest this change does produce, in later changes.
- No release stage beyond the promotion: re-tagging the promoted digest into a
  release reference after signing belongs to a later stage.
- No multi-architecture build, no registry build cache (`--cache-from`), no
  push retry loop, no registry retention or staging-tag cleanup policy.
- No change to the `Dockerfile` or to the runtime image.
- No hook-time build or scan: both need a built image and network, so they
  stay CI-only.

## Decisions

### D1. Staging push, scan from the registry, promotion as the only published reference

The pipeline order becomes:

```
 docker-build (stage: package)     container-scan (stage: secure)     docker-promote (stage: secure)
 ------------------------------    --------------------------------    -------------------------------
 buildah build                     trivy image                        buildah pull <registry>@sha256:D
 buildah login (password-stdin)      <registry>@sha256:D              buildah push <registry>:<commit>
 buildah push <registry>:staging   verdict pass -> CRITICAL/HIGH      --digestfile -> D'
 --digestfile -> D                 write reports/trivy-image.sarif    D' == D, else fail closed
 reports/image-digest.txt,         artifacts: SARIF (when: always)    reports/pushed-image-*.{txt,env}
 reports/image.env                                                    artifacts: pushed digest (when: always)
```

- The staging push puts the image in the project registry before the scan.
  This is the owner's chosen trade-off, replacing the scan-before-push design
  of the original proposal: the registry is the carrier between jobs, and the
  guarantee moves from "the registry never receives an unscanned image" to
  "the published reference is never created before the scan passed and is
  exactly the scanned digest". The `staging` tag is the intra-pipeline
  handoff; every step after the push addresses the image by digest, so a
  concurrent pipeline overwriting `staging` cannot change what is scanned or
  promoted.
- `docker-promote` declares `needs: [docker-build, container-scan]` with
  `dependencies: [docker-build]` so it receives the digest but not the scan
  reports, and its `needs` edge makes it run only if the scan succeeded.
- A blocked scan leaves the staged image in the registry (registry retention
  and staging-tag cleanup stay out of scope) and creates no commit tag.

Alternatives rejected:

- **Scan before any push, carry the image between jobs as an artifact.** The
  original design. It requires one job image that contains both buildah and
  Trivy; no mainstream pinned image has both, a combined custom image breaks
  the pinning discipline, and the artifact round-trip measured in the format
  trial mutates or re-serializes manifests. The owner chose the
  staging-scan-promote flow instead.
- **Scan the `staging` tag instead of the digest.** The tag can move between
  the push and the scan (concurrent pipelines share it); scanning by tag could
  consume a different manifest than the one promoted. Digest addressing is
  measured and cheap.
- **Push once to a throwaway registry started inside the pipeline and scan
  that.** More infrastructure than the project registry, and the project
  registry is already access-controlled.

### D2. The registry is the carrier; digests are the identity

The build job pushes the staged image and records the digest the registry
retained (`--digestfile`), published as `reports/image-digest.txt` and
`reports/image.env` (a dotenv artifact GitLab injects as `IMAGE_DIGEST` into
dependent jobs). The scan scans `<registry image path>@sha256:<IMAGE_DIGEST>`;
the promotion pulls `@sha256:<IMAGE_DIGEST>`, pushes the commit tag, re-reads
the retained digest with `--digestfile` and fails closed naming both digests on
any mismatch.

- The recorded digest is the registry-retained digest, never the local build
  record: buildah normalizes the manifest on copy (measured), so the local
  record's digest is not what the registry stores.
- `reports/image.env` travels as a dotenv artifact (`dependencies:
  [docker-build]`); no image layers cross job boundaries as artifacts.
- The promoted digest equals the scanned digest by construction (same manifest
  bytes re-tagged) and is verified at runtime (re-read via `--digestfile`),
  so the guarantee does not rest on the measured behavior alone.

Alternatives rejected:

- **Read the digest from the local image record before pushing.** Measured
  wrong: the record digest mutates on export and push.
- **Export an OCI layout / Docker archive and carry it as an artifact.**
  Measured: the Docker archive changes the digest at every hop and Trivy
  rejects an OCI layout tar; and with the registry as the carrier no artifact
  transport is needed at all.

### D3. Three scripts, one responsibility each

| Script | Inputs | Output | Blocks on |
| ------ | ------ | ------ | --------- |
| `ci/docker-build.sh` | `Dockerfile`, buildah, registry address/path/user/password | `IMAGE_DIGEST` recorded in `reports/image-digest.txt` + `reports/image.env` | missing Dockerfile, build tool, registry configuration or credentials; build, push or login error; missing digest |
| `ci/container-scan.sh` | `IMAGE_DIGEST`, registry image path, `TRIVY_CACHE_DIR`, `.trivyignore`, optional `VEX_FILE` | `reports/trivy-image.sarif` (+ full JSON) | missing digest or registry path; CRITICAL/HIGH not justified by VEX; scan error; missing report |
| `ci/docker-promote.sh` | `IMAGE_DIGEST`, registry image path/user/password, `CI_COMMIT_SHA` | pushed digest in `reports/pushed-image-digest.txt` + `reports/pushed-image.env` | missing digest, registry path, credentials or commit; login, pull or push error; promoted digest differs from the scanned one |

`ci/container-scan.sh` uses the same verdict/evidence split as `ci/sca.sh`:
a severity-filtered verdict pass with `--exit-code 1`, a full JSON pass, and a
SARIF pass, all sharing `.trivyignore`, `VEX_FILE`, the prefetched database
(`--cache-dir` + `--skip-db-update`) and `--scanners vuln`, against the
registry digest reference.

### D4. buildah storage stays project-scoped and job-local

The build and promotion jobs set `STORAGE_DRIVER=vfs` and a project-scoped
`containers-storage` root plus a buildah run-root under the project directory,
so nothing escapes the working directory and no state is shared across jobs —
each job fetches what it needs from the registry by digest. The scan job needs
no buildah storage at all.

Alternatives rejected: `BUILDAH_FORMAT=oci` (the registry consumes OCI
manifests natively, so the format choice buys nothing here; the default is
kept to match the pinned base images); rootless with `--isolation chroot`
(rootless-in-rootless needs the documented unshare capability on the runner,
so it is not enabled by default; it can be adopted later without changing a
script contract).

### D5. Pinned buildah image

`BUILDAH_IMAGE=quay.io/buildah/stable:v1.41.5@sha256:37fa3027bd4b1d76a0001c6bb7349b63c48ebbaee8fa5f47e6097f5e88f6447c`
goes in `ci/tool-images.env`, is required by `ci/check-digests.sh`, and is
declared once as `$BUILDAH_IMAGE` in `.gitlab-ci.yml`. The tag is the version
pin and the digest the integrity pin, as with Semgrep, Kingfisher and Trivy.
The digest is the manifest of the multi-arch index (linux amd64/arm64/ppc64le/
s390x), resolved from the registry manifest endpoint and verified by hashing
the index body.

### D6. Registry authentication: platform-provided ephemeral credentials

All three registry-authenticated steps use `CI_REGISTRY_USER` /
`CI_REGISTRY_PASSWORD`, which GitLab generates per job and revokes when the job
ends. The password reaches `buildah login --password-stdin` on standard input
in the build and promotion jobs, and the scanner through Trivy's documented
`TRIVY_PASSWORD` environment variable in the scan job — never an argument, not
a pipeline `variables:` entry, not a file, not a log line.

This supersedes the "exchange an OIDC id_token for registry credentials"
assumption in the archived pipeline design and in `openspec/config.yaml`: the
registry token endpoint authenticates Basic credentials only, so there is no
id_token exchange to implement. The "no long-lived registry credential, no
secret in a pipeline variable" rule still holds, because the platform mints
the credentials for the job rather than the project holding them.

`CI_JOB_TOKEN` was considered and rejected as the default: it is equally
ephemeral, but `CI_REGISTRY_USER` / `CI_REGISTRY_PASSWORD` is the pair GitLab
presents for image jobs and keeps the registry user distinct from the job
token, which a later stage may need for other APIs. One pair keeps a single
code path.

Alternatives rejected: a deploy token or project access token (long-lived
credentials in project settings, exactly what the context forbids); an OIDC
exchange shim (a service to operate and a credential issuer outside the
project).

### D7. Adapter wiring and artifacts

A new module `ci/templates/package.yml` holds `docker-build`; a new module
`ci/templates/secure.yml` holds `container-scan` and `docker-promote`:

```yaml
docker-build:            # package
  image: $BUILDAH_IMAGE  # entrypoint cleared if the image defines one
  variables: { STORAGE_DRIVER: vfs, ...project-scoped storage roots }
  script: [ci/docker-build.sh]
  artifacts: { when: always, paths: [reports/image-digest.txt, reports/image.env] }

container-scan:          # secure
  image: $TRIVY_IMAGE (entrypoint cleared)
  needs: [docker-build, vuln-db]
  dependencies: [docker-build]    # the digest dotenv artifact
  cache: { key: trivy-db, paths: [.trivycache/], policy: pull }
  script: [ci/container-scan.sh]
  artifacts: { when: always, paths: [reports/trivy-image.sarif] }

docker-promote:          # secure
  image: $BUILDAH_IMAGE
  needs: [docker-build, container-scan]
  dependencies: [docker-build]    # the digest dotenv artifact, not the scan report
  variables: { STORAGE_DRIVER: vfs, ...project-scoped storage roots }
  script: [ci/docker-promote.sh]
  artifacts: { when: always, paths: [reports/pushed-image-digest.txt, reports/pushed-image.env] }
```

None of the three extends `.node`: none installs Node dependencies or calls a
pnpm script. Publishing the digest as both a plain file and a dotenv artifact
keeps the value readable in the job log and consumable by later stages; the
"a successful job must have a digest" rule is enforced by each script's exit
status, not by YAML. TLS verification stays on for the GitLab registry
(default); only a local HTTP trial registry needs an out-of-band
`registries.conf`, which is test infrastructure, never a script flag.

### D8. Testing strategy: stubs, no network

| Level | What it covers | Where |
| ----- | -------------- | ----- |
| Script unit (ShellSpec) | every branch of `ci/docker-build.sh`, `ci/container-scan.sh`, `ci/docker-promote.sh` against stub `buildah`/`trivy` on PATH recording arguments and stdin length: staging push target and no other tag, digest recorded from the push result, scan by digest reference, promotion pull by digest and digest re-read, MEDIUM/LOW pass and CRITICAL/HIGH block, scan error and missing report block, credential only on stdin / in the scanner env, no artifacts on failure | `spec/docker_build_spec.sh`, `spec/container_scan_spec.sh`, `spec/docker_promote_spec.sh` |
| Guard unit (ShellSpec) | the `BUILDAH_IMAGE` required entry and a bare-tag fixture failing `ci/check-digests.sh` | `spec/check_digests_spec.sh` |
| Adapter (static) | schema check of both modules, the `image:` digest rule, digest guard over the pinned file | `pnpm lint`, `pnpm test:shell`, `mise exec -- check-jsonschema`, `ci/sast.sh` |
| Real registry (local trial) | the recorded digest equals the registry's `Docker-Content-Digest`; `--digestfile` correctness; promotion re-read | one-off container runs against a digest-pinned local registry (done during the format trial) |
| Real pipeline (CI) | the staged digest equals the scanned digest and the promoted digest; a blocking sample stops the promotion; a bad credential fails closed | GitLab pipeline |

The stubs make every scenario hermetic: no registry, no network, no wall clock.
The real pipeline runs only in CI; its evidence is the digest artifacts, the
SARIF, and the registry tag the promotion created.

## Risks / Trade-offs

- [The staged image sits in the registry during the scan window, and a failed
  scan leaves it there] → the accepted trade-off of the staging-scan-promote
  flow: the project registry is access-controlled, the published reference is
  never created before the gate, and later stages address the image by digest,
  never by `staging`. Registry retention and staging cleanup stay out of
  scope; a later change can add a cleanup job without touching the scripts.
- [Two concurrent pipelines share the `staging` tag] → the tag may be
  overwritten between the push and the scan, but every step after the push is
  digest-addressed: the scan and the promotion consume the manifest the
  build recorded, whatever the tag currently points at.
- [The promoted digest could differ from the scanned one] → the promotion
  pulls by digest and re-reads the retained digest via `--digestfile`, failing
  closed naming both digests; the format trial measured the re-tagged push
  digest-stable, and the runtime check does not depend on that measurement.
- [`buildah push --digestfile` is the only in-job digest reader] → it is part
  of the pinned buildah's documented interface; a buildah bump re-runs the
  build, scan and promotion trials (README refresh procedure).
- [buildah inside a container is sensitive to the runner's storage and
  capabilities] → `STORAGE_DRIVER=vfs` and a project-scoped storage root;
  rootless-in-rootless (unshare capability) becomes a documented follow-up if
  the runner supports it, with no script change.
- [The scan needs registry access and credentials] → the per-job ephemeral
  pair (D6); the scan fails closed when they are missing, and a registry
  outage fails the scan job rather than silently skipping it.
- [The digest files are the only bridge between jobs] → they are published
  `when: always` and verified in every consumer: a missing or malformed digest
  fails the scan and the promotion closed.

## Migration Plan

One commit sequence: `BUILDAH_IMAGE` in the pinned file and the guard (tests
first, done), then `ci/docker-build.sh` (build + staging push + digest) with
its ShellSpec suite, then `ci/container-scan.sh` (scan from the registry) and
`ci/docker-promote.sh` with their suites, then the package and secure modules
and the removal of the two placeholders, then the README and the context
amendment. Rollback is a revert: `docker-build` and `container-scan` return to
`deferred.yml`, and `dast` and `supply-chain` are unaffected.
