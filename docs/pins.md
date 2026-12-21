# Pin and digest refresh procedures

### Refreshing the GitHub adapter's pins

- **Action SHAs.** The four actions are pinned by full commit SHA, resolved
  against the official repositories. To bump a pinned major tag (never a
  mutable reference), resolve the tag to the commit it points to and update
  the `uses:` lines (in the three workflow files and, for checkout and
  cache, in the composites that carry them):

  ```sh
  git ls-remote https://github.com/actions/checkout 'refs/tags/v7*'
  # the tag line's SHA is the commit to pin; repeat for
  # upload-artifact (v7), download-artifact (v8) and cache (v6)
  ```

  An action bump is an explicit reviewable change, like an image digest: land
  it, and let the hooks and one real run re-prove the workflow
  (`mise exec -- check-jsonschema --builtin-schema vendor.github-workflows
  .github/workflows/ci.yml`, the same command for
  `.github/workflows/analysis.yml` and `.github/workflows/supply-chain.yml`,
  then `pnpm test:py`).
- **Image digests live in five places.** A digest refresh (see
  "Refreshing a pinned image digest") updates `ci/common/tools/tool-images.env` (the
  single source), the GitLab root `variables:` block, the two cluster
  files' image references (`analysis.yml` and `supply-chain.yml` — their
  job containers and `image-run` inputs; the caller carries none), and
  the Dockerfile's two `ARG` pins, in one reviewable change; the adapters'
  wiring suites fail until everything matches the pinned file.
- The workflow is schema-checked in `pre-commit` (staged
  `.github/workflows/*.yml` against the vendored `vendor.github-workflows`
  builtin, the same pinned `check-jsonschema`), so a malformed workflow is
  caught before it reaches the provider.

### Refreshing a pinned image digest

Every base image is referenced as `tag@sha256:<digest>`; a bare tag is refused
by the digest guard (`PYTHONPATH=ci/common python3 -m gates.check_digests`, the
`check-digests` job). To update a pin:

1. Resolve the new digest:
   `docker buildx imagetools inspect <registry/image:tag>` and read the
   multi-arch index `Digest` (for quay.io images the registry's manifest
   endpoint `GET /v2/<name>/manifests/<tag>` with the index Accept header
   works too; verify by hashing the returned index body). For `PYTHON_IMAGE`
   the same procedure applies: `docker buildx imagetools inspect
   python:3.13-slim`, then pin the resolved digest — and keep the local
   interpreter on the same 3.13 minor (`mise.toml`).
2. Update the reference — the two `ARG` pins at the top of the `Dockerfile`
   (build stage, distroless runtime), the entry in `ci/common/tools/tool-images.env`
   (Trivy — `aquasec/trivy` serves the `iac` job; buildah serves the
   `docker-build` job; Alpine serves
   the `grype-db`, `sca`, supply-chain and promotion jobs; `python:3.13-slim` is
   `PYTHON_IMAGE`, the host of every gate preparation and the gate-logic
   tests; CBOMkit-theia (`ghcr.io/cbomkit/cbomkit-theia`) is
   `CBOMKIT_THEIA_IMAGE`, the host of the `cbom-image` job), or every job
   `image:` line in `.gitlab-ci.yml`
   that reuses the Node build image — and commit the change for review.
   Every digest is now declared in five places and they must move
   together: the pinned file `ci/common/tools/tool-images.env` (the single source),
   the GitLab root `variables:` block, the two GitHub cluster files'
   image references (`analysis.yml` and `supply-chain.yml` — their job
   containers and `image-run` inputs; the caller carries none), and the
   Dockerfile's two `ARG` pins — the adapters' wiring suites fail until
   everything matches the pinned file. For quay.io images, measure the registry's rebuild behavior
   first: the `skopeo/stable` stream used to rebuild its tags — including
   the versioned ones — and garbage-collect the previously pinned
   manifests (measured twice, 2026-12-08 and 2026-12-09, the runner's
   pull 404ing each time); that stream left the pipeline with the regctl
   change (the promotion installs its tool from a GitHub release), and the
   remaining quay.io pin (`buildah/stable`) is the one the discipline
   still guards: re-resolving the digest is the refresh, and a recurring
   rebuild-and-GC pattern there would re-open the install-script question
   for that tool too.
   A supply-chain tool version bump is the same kind of reviewable change:
   bump the version in `ci/common/tools/tool-versions.list` (`SYFT_VERSION`,
   `GRYPE_VERSION`, `COSIGN_VERSION`, `CDXGEN_CBOM_VERSION`,
   `CYCLONEDX_CLI_VERSION` or `REGCTL_VERSION`) **and the matching
   `*_SHA256` entry together** — a version bump is a digest bump. Resolve
   the new digest out of band at review time: fetch the release's published
   checksums file (for `CDXGEN_CBOM`, the asset's `.sha256` sidecar; for
   `CYCLONEDX_CLI` and `REGCTL`, which publish none, hash the release asset
   itself), extract the matching asset's sha256, and commit it beside the
   version. After that, nothing fetches a checksum at runtime: every
   installer (`ci/common/tools/install-*.sh`) verifies the downloaded
   artifact — and the cached copy, identically — against the committed
   digest in-repo before anything is installed, so a wrong or missing
   recorded digest fails closed on the first install (verification, never
   trust). The cdxgen and cyclonedx-cli binaries need more of the runtime
   than the Alpine base ships — the C++ runtime libraries (`libstdc++`,
   `libgcc`) and, for the .NET cyclonedx-cli, ICU (`icu-libs`) — and both
   installers preinstall them from the base's own repository at job start
   (`ensure_apk_packages` in `ci/common/tools/lib.sh`; measured on the first run,
   2026-12-02; no-op where no package manager exists, and the
   digest verification stays fail-closed). regctl's asset is a static Go
   binary: no runtime libraries to preinstall.
3. Re-run the gates it feeds: `PYTHONPATH=ci/common python3 -m gates.check_digests`,
   `pnpm lint`,
   `pnpm lint:py`, `pnpm typecheck`, `pnpm test`, `pnpm test:py`,
   `pnpm build`, then rebuild the image and
   rerun the scanners without a baseline
   (`python3 ci/common/gates/local.py secrets`, `python3 ci/common/gates/local.py sast`):
   full history for secrets, whole tree for static analysis. For a Grype
   version bump, re-run **both vulnerability gates** — the SCA source scan
   (`ci/common/wrappers/run-sca.sh` with a prefetched `GRYPE_DB_CACHE_DIR`, trial commands
   above) and the matcher pass against a catalogued image — clean on this
   repository, and once on a deliberately vulnerable lockfile and a
   deliberately vulnerable base image, so the verdict path is proven
   against the new scanner version; a fresh database also re-reports the
   base, so re-check `vex/openvex.json` (see below). For a `TRIVY_IMAGE`
   digest bump, rerun the IaC gate inside the new pinned image
   (`ci/common/wrappers/run-iac.sh`) — clean on this repository — and once on a
   deliberately misconfigured Dockerfile. For a buildah bump, re-run the
   build, the matcher and the promotion against the trial registry (the
   commands above): the recorded digest must equal the registry's
   `Docker-Content-Digest` at both the staging push and the promotion, and
   the promotion must refuse a mismatched digest. A buildah bump always
   re-runs the whole build: the storage is ephemeral and cold, so every
   bump re-downloads the base layers and re-runs every step. For a regctl
   version/digest bump, re-run the promotion (the trial commands above):
   the copy must preserve the staged digest, the authentication failure
   must still fail the wrapper closed, and the retained-digest read must
   still equal the staged digest. For a supply-chain tool
   version bump (`ci/common/tools/tool-versions.list`), re-run the supply-chain evidence
   gate against a staged image: the install scripts verify the new release
   assets against their committed digests, the SBOM (both formats), the
   OpenVEX, the attestations, the signature and the offline verification
   must all succeed, and a deliberately bad sample (a dropped VEX
   statement, a tampered digest, a mismatched asset) must still fail the
   gate. After any base-image
   bump — and whenever a fresh database reports a new HIGH on the base —
   re-review `vex/openvex.json`: the
   statements name the affected package PURLs of the shipped base version and
   must be re-justified (or dropped, letting the gate speak) against the new
   package inventory.

Local scanner binaries follow the same discipline through `mise.toml`: bump
the version (and checksum, where the backend supports one), run
`mise install`, and re-run the hooks. Semgrep rules are refreshed by bumping
`SEMGREP_RULES_SHA` **and `SEMGREP_RULES_SHA256` together** in
`ci/common/semgrep/semgrep-rules.list` — the revision sha is the only
revision mechanism (the cache key changes with it) and the tarball digest is
the byte-level pin: resolve the pinned revision's tarball out of band at
review time, commit its sha256 beside the revision, and the rule-set builder
compares every fetched tarball against it before extracting anything (a
missing or mismatched digest fails the build closed). Then re-run
`python3 ci/common/gates/local.py sast` without
a baseline (whole-tree scan). `vexctl` (OpenVEX authoring for
`vex/openvex.json`) is mise-pinned through the aqua backend, which verifies
the GitHub release checksums; the supply-chain job applies and attests these
statements in CI.
