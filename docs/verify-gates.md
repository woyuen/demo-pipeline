# Verifying the gates against real scanners

### Image digest identity

buildah normalizes the image manifest on every copy, measured on the pinned
`buildah/stable:v1.41.5` image: the storage-record digest
(`buildah inspect --format '{{.FromImageDigest}}'`), the digest of an exported
Docker archive, and the digest the registry retains are three different
values. The authoritative identity is therefore what the registry retains,
which `buildah push --digestfile` reports — verified against a live registry's
`Docker-Content-Digest` during the trial:

| measured hop                                    | digest              |
| ----------------------------------------------- | ------------------- |
| storage record of the built image               | `bf6ec2a7…`         |
| manifest in an exported `docker-archive`        | `45d9ded2…`         |
| manifest in an exported `oci-archive`           | `83ee873d…`         |
| registry `Docker-Content-Digest` after the push | `83ee873d…`         |
| `buildah push --digestfile` content             | `83ee873d…` (equal) |

The pipeline flow is **stage → scan → evidence → promote**: the build job pushes the image
to `<registry image path>:staging`, records the registry-retained digest in
`reports/image-digest.txt` and `reports/image.env`, the scan job scans
`<registry image path>@sha256:<digest>` from the registry, the
supply-chain evidence jobs produce the signed SBOM, VEX and CBOM evidence for that same
digest, and the promotion
job — only after the scan and the supply-chain evidence passed — pulls the
staged image **by digest** and publishes it under
`<registry image path>:<commit SHA>`, re-reading the retained digest and
failing closed on any mismatch. Every step after the staging push addresses
the image by digest, so the floating `staging` tag is only the intra-pipeline
handoff.

Local verification commands (executed during the trial; in CI the registry
credentials are the per-job ephemeral `CI_REGISTRY_USER` /
`CI_REGISTRY_PASSWORD` GitLab provides, and `ci/common/wrappers/run-docker-build.sh` reads them
from the environment):

```sh
# a throwaway TLS registry (digest-pinned image, self-signed CA)
docker run -d --name trial-registry -p 127.0.0.1:5000:5000 \
  -e REGISTRY_HTTP_ADDR=0.0.0.0:5000 \
  -e REGISTRY_HTTP_TLS_CERTIFICATE=/certs/registry.crt \
  -e REGISTRY_HTTP_TLS_KEY=/certs/registry.key \
  -v "$PWD/reports/format-trial/tls:/certs:ro" \
  registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373

# the real build script inside the pinned buildah image; SSL_CERT_FILE trusts
# the trial CA without touching the image, and the storage stays in reports/
docker run --rm --network host --cap-add SYS_ADMIN --cap-add SYS_RESOURCE \
  --security-opt apparmor=unconfined \
  --entrypoint /bin/sh \
  -e CONTAINERS_STORAGE_CONF=/work/reports/format-trial/storage-build.conf \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/registry.crt \
  -e BUILDAH_ISOLATION=chroot \
  -e CI_REGISTRY=localhost:5000 \
  -e CI_REGISTRY_IMAGE=localhost:5000/trial/build \
  -e CI_REGISTRY_USER=ci-user \
  -e CI_REGISTRY_PASSWORD="<per-job ephemeral password>" \
  -v "$PWD:/work" -w /work \
  "$(grep '^BUILDAH_IMAGE=' ci/common/tools/tool-images.env | cut -d= -f2-)" \
  ./ci/common/wrappers/run-docker-build.sh

# the ground truth: the digest the registry retained for the staged image
curl -sI --cacert reports/format-trial/tls/registry.crt \
  "https://localhost:5000/v2/trial/build/manifests/staging" \
  -H "Accept: application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
# the same value the build script recorded (reports/image-digest.txt):
TRIAL_DIGEST=<the Docker-Content-Digest the curl above returned>

# the promotion: the pinned Alpine base through the runtime fallback (the
# promotion job's own shape) — regctl installed at job start by the
# committed-digest installer, one registry-to-registry regctl image copy
# from the staged digest to the commit tag, then the wrapper re-reads the
# digest the registry retains for the tag (regctl manifest get) and compares
# it against the staged digest. The trial registry's self-signed CA rides a
# combined bundle (the trial CA appended to the pinned base's own CA
# bundle, mounted over /etc/ssl/certs/ca-certificates.crt — the base's
# busybox wget validates the release download against it, and SSL_CERT_FILE
# carries it to regctl; in CI the registry's certificate is public and
# neither is needed). Hand-set contract values (the audit needs the CI
# evidence set; a GitLab job receives them injected).
TRIAL_COMMIT=$(git rev-parse HEAD)
mkdir -p reports ci/cache/tarball-cache
cat /etc/ssl/certs/ca-certificates.crt reports/format-trial/tls/registry.crt \
  > reports/format-trial/tls/ca-bundle.crt
docker run --rm --network host \
  -v "$PWD/reports/format-trial/tls/ca-bundle.crt":/etc/ssl/certs/ca-certificates.crt:ro \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/ca-bundle.crt \
  -e CI_REGISTRY=localhost:5000 \
  -e CI_REGISTRY_IMAGE=localhost:5000/trial/build \
  -e CI_REGISTRY_USER=ci-user \
  -e CI_REGISTRY_PASSWORD="<per-job ephemeral password>" \
  -e CI_COMMIT_SHA="$TRIAL_COMMIT" \
  -e IMAGE_DIGEST="$TRIAL_DIGEST" \
  -v "$PWD":/work:ro \
  -v "$PWD/reports":/work/reports \
  -v "$PWD/ci/cache/tarball-cache":/work/ci/cache/tarball-cache \
  -w /work \
  "$(grep '^ALPINE_IMAGE=' ci/common/tools/tool-images.env | cut -d= -f2-)" \
  sh -c 'ci/common/tools/install-regctl.sh && ci/common/wrappers/run-docker-promote.sh'
# Measured (2026-12-09, regctl 0.12.0): the copy preserved the staged digest
# exactly — the registry retained sha256:<the staged digest> for the commit
# tag (re-read by the wrapper and confirmed against the registry's
# Docker-Content-Digest), reports/pushed-image-digest.txt and
# reports/pushed-image.env record it, and the wrapper exits 0.

# the fail-closed sample: wrong credentials fail the authentication before
# anything is addressed (an htpasswd-protected throwaway registry, so the
# ping rejects the login); the wrapper exits non-zero, no copy runs, and no
# pushed-digest artifact is published as evidence of success
htpasswd -Bbn trial-user "<per-job ephemeral password>" > reports/format-trial/auth/htpasswd
docker run -d --name trial-registry-auth -p 127.0.0.1:5001:5000 \
  -e REGISTRY_HTTP_ADDR=0.0.0.0:5000 \
  -e REGISTRY_HTTP_TLS_CERTIFICATE=/certs/registry.crt \
  -e REGISTRY_HTTP_TLS_KEY=/certs/registry.key \
  -e REGISTRY_AUTH=htpasswd \
  -e REGISTRY_AUTH_HTPASSWD_REALM="trial" \
  -e REGISTRY_AUTH_HTPASSWD_PATH=/auth/htpasswd \
  -v "$PWD/reports/format-trial/tls:/certs:ro" \
  -v "$PWD/reports/format-trial/auth/htpasswd:/auth/htpasswd:ro" \
  registry@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373
docker run --rm --network host \
  -v "$PWD/reports/format-trial/tls/ca-bundle.crt":/etc/ssl/certs/ca-certificates.crt:ro \
  -e SSL_CERT_FILE=/work/reports/format-trial/tls/ca-bundle.crt \
  -e CI_REGISTRY=localhost:5001 \
  -e CI_REGISTRY_IMAGE=localhost:5001/trial/build \
  -e CI_REGISTRY_USER=trial-user \
  -e CI_REGISTRY_PASSWORD="definitely-wrong-password" \
  -e CI_COMMIT_SHA="$TRIAL_COMMIT" \
  -e IMAGE_DIGEST="$TRIAL_DIGEST" \
  -v "$PWD":/work:ro \
  -v "$PWD/reports":/work/reports \
  -v "$PWD/ci/cache/tarball-cache":/work/ci/cache/tarball-cache \
  -w /work \
  "$(grep '^ALPINE_IMAGE=' ci/common/tools/tool-images.env | cut -d= -f2-)" \
  sh -c 'ci/common/tools/install-regctl.sh && ci/common/wrappers/run-docker-promote.sh'
# exits non-zero: "promote: registry authentication failed for 'localhost:5001'"
```

### Image matcher verification (real scanner)

Executed against the pinned Syft 1.57.2 and Grype 0.122.1 (installed by
`ci/common/tools/install-syft.sh` / `ci/common/tools/install-grype.sh`) and the pinned distroless base
the Dockerfile builds on. The matcher consumes a Syft catalogue of the image
by digest — never a registry contact — and carries the image blocking
verdict (`--fail-on` from the shared threshold) with the committed
`vex/openvex.json` applied; a statement must name the affected **package
PURL** — image-level product identifiers do not match:

```sh
# the catalogue and the matcher trial (reports/ is gitignored)
mkdir -p reports/matcher-trial
INSTALL_DIR="$PWD/reports/grype-trial" ci/common/tools/install-syft.sh
INSTALL_DIR="$PWD/reports/grype-trial" ci/common/tools/install-grype.sh
GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" PATH="$PWD/reports/grype-trial:$PATH" \
  ci/common/wrappers/grype-db.sh
PATH="$PWD/reports/grype-trial:$PATH" syft -q \
  docker:gcr.io/distroless/nodejs26-debian13@sha256:a84242e747fbb5aaaa0180c273b6f7130ca34b3300082192ef58eea96089eb3c \
  -o syft-json=reports/matcher-trial/sbom.syft.json
GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" PATH="$PWD/reports/grype-trial:$PATH" \
  grype -q \
  sbom:reports/matcher-trial/sbom.syft.json \
  --fail-on high --vex vex/openvex.json \
  -o json=reports/matcher-trial/grype.json \
  -o cyclonedx-json=reports/matcher-trial/grype.cdx.json \
  -o sarif=reports/matcher-trial/grype.sarif
```

Measured (2026-12-02, fresh database): the pass exits 0 with every HIGH
finding on the base (the `fix_deferred` OpenSSL issues of `libssl3t64`, the
glibc gettext issue, and the libstdc++ issues of the GCC runtime) suppressed
by the committed statements — each recorded in the report's
`ignoredMatches` beside the statements that justify it. Removing a
statement brings its finding back into the blocking set and the pass exits
2: the verdict is live, not decoration. A deliberately vulnerable base
(e.g. `debian:11`, catalogued the same way) blocks: exit 2, its HIGH/CRITICAL
findings live in the report, and no promotion job runs.

### SCA gate verification (real scanner)

The SCA gate is one Grype invocation over the repository source (measured on
the pinned Grype 0.122.1 with a locally prefetched database; the measured
facts are recorded in the `ci/common/wrappers/run-sca.sh` header): the complete reports are
written before the blocking exit (`--fail-on` exits 2 on a finding at or
above the threshold), a finding a committed `not_affected` statement justifies
stays outside the blocking set (it moves to `ignoredMatches`), and the source
scan catalogues `pnpm-lock.yaml`, `package.json` and `requirements.txt` (the
preparation adds `package.json` through `SYFT_SELECT_CATALOGERS` — the default
directory cataloger is lockfile-only on syft 1.57.2). Measured on the first
run after the `grype-db` artifact handoff landed (2026-12-08): within the
`dir:.` target the go-module binary cataloger also reads the modules linked
into the scanner's own binary, so the scan scope excludes the job scratch
directories the `sca` container itself creates — `ci/cache/grype-bin/` (the writable
bin mount), `ci/cache/grypedb/` (the prefetched database) and `ci/cache/tarball-cache/` (the
release tarballs); without it the gate blocked on its own grype binary (a
HIGH advisory with no fix version published). These are scan-scope
exclusions only: vulnerability exclusions remain the committed VEX
statements. The trial:

```sh
# the pinned Grype (committed-digest-verified install) and the prefetched database
INSTALL_DIR="$PWD/reports/grype-trial" ci/common/tools/install-grype.sh
GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" PATH="$PWD/reports/grype-trial:$PATH" \
  ci/common/wrappers/grype-db.sh

# the real gate against this checkout: preparation + wrapper through the
# local entry — exits 0 with reports/grype-sca.json and reports/grype-sca.sarif
# written (this repository is clean)
PATH="$PWD/reports/grype-trial:$PATH" GRYPE_DB_CACHE_DIR="$PWD/reports/grype-db" \
  VEX_FILE=vex/openvex.json python3 ci/common/gates/local.py sca
```

A deliberately vulnerable dependency sample (a `requirements.txt` pinning e.g.
`pyyaml==5.1`, catalogued and matched offline against the prefetched database)
blocks: exit non-zero, the finding named in `reports/grype-sca.sarif`, and
both reports still written. The same sample with a committed `not_affected`
OpenVEX statement naming its purl passes: exit 0, the finding recorded in the
report's `ignoredMatches`.
