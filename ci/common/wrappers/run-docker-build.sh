#!/bin/sh
# Image build execution wrapper (design D1, D2, D5): the merged trivial
# pair — no preparation job, no contract dotenv. The wrapper guards the
# trivial inputs it consumes fail-closed (naming what is missing) and
# composes the staging reference and the storage-conf path itself; the
# provider YAML carries no flags, thresholds, or exit-code mapping of its
# own, and the wrapper carries no gate policy of its own — only the
# presence-and-format guards of these inputs.
# Builds the production image from the repository Dockerfile with buildah
# (no daemon), pushes it to the project registry under the `staging` tag,
# and records the digest the registry retained for that push in two report
# artifacts:
#   reports/image-digest.txt  the bare sha256 digest
#   reports/image.env         IMAGE_DIGEST=<digest> (dotenv artifact)
# Layer measurements (design D1, revised decision — the cache is removed):
# recorded on the pinned BUILDAH_IMAGE
# quay.io/buildah/stable:v1.41.5@sha256:37fa3027bd4b1d76a0001c6bb7349b63c48ebbaee8fa5f47e6097f5e88f6447c
# (vfs, chroot isolation), so a future change can re-open the question with
# the same instruments:
#   - The build is cold and fast: 75 s locally, ~2–3 minutes in CI — under
#     the 3-minute line the build-cache decision table draws, so the cache
#     was removed: the persisted-storage fill and save cost more than the
#     warm run saved.
#   - Layer reuse across processes requires --layers (BUILDAH_LAYERS=true):
#     without it every RUN step re-executes even with a persisted graphroot.
#     With it, a second build over the same storage root served all steps
#     from cache (cold 75 s → warm 20 s, no dependency re-download).
#   - A changed input re-executes only the changed steps.
#   - A buildah login with a storage-conf-scoped graphroot writes no
#     credential into it (the authfile lands in the ephemeral runroot).
#   - A storage configuration path must be absolute: buildah's build
#     subprocesses cannot resolve a relative one (the copier subprocess
#     stat'ed the relative path from its own working directory).
#   - The fuse-overlayfs driver ships in the image and often halves build
#     time, but requires a privileged runner (measured refused in this
#     unprivileged job) — a runner operator decision, not an adapter change.
# The staging push is the pipeline's handoff to the scan; the final
# <commit SHA> reference is created only by ci/common/wrappers/run-docker-promote.sh after
# the scan passed. The recorded digest is read from the push result
# (--digestfile) — the identity the registry retains — never from the local
# build record, whose digest buildah mutates on copy. The push result is
# recorded verbatim: a malformed digest is rejected by the consuming steps
# (the catalogue wrapper and the promotion), naming IMAGE_DIGEST.
# The credentials reach buildah through the job environment (the password on
# standard input) and nowhere else.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"

# Fail-closed guards (design D5): the trivial inputs are validated here,
# before any tool runs.
: "${CI_REGISTRY:?CI_REGISTRY is not set (the pipeline provides the registry address)}"
: "${CI_REGISTRY_IMAGE:?CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)}"
: "${CI_REGISTRY_USER:?CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)}"
: "${CI_REGISTRY_PASSWORD:?CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)}"
if [ ! -f Dockerfile ]; then
  echo "build: no Dockerfile at the repository root ('$(pwd)/Dockerfile')" >&2
  exit 1
fi
BUILD_STAGING_REF="$CI_REGISTRY_IMAGE:staging"

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

# Build from the repository Dockerfile into the job's ephemeral buildah
# storage: a cold build by measurement (see the header), no project cache.
if ! buildah build -t "$BUILD_STAGING_REF" -f Dockerfile .; then
  echo "build: image build failed" >&2
  exit 1
fi

# Authenticate with the ephemeral per-job credentials: the password reaches
# buildah on standard input and nowhere else.
if ! printf '%s' "$CI_REGISTRY_PASSWORD" | buildah login --password-stdin -u "$CI_REGISTRY_USER" "$CI_REGISTRY"; then
  echo "build: registry authentication failed for '$CI_REGISTRY'" >&2
  exit 1
fi

# Stage the image: the pipeline's handoff to the scan. --digestfile captures
# the digest the registry retained for the pushed manifest.
if ! buildah push --digestfile "$tmp" "$BUILD_STAGING_REF" "docker://$BUILD_STAGING_REF"; then
  echo "build: staging push of '$BUILD_STAGING_REF' failed" >&2
  exit 1
fi

# The record step: write both artifacts from the push result.
digest=$(tr -d '[:space:]' <"$tmp")
mkdir -p reports
printf '%s\n' "$digest" >reports/image-digest.txt
printf 'IMAGE_DIGEST=%s\n' "$digest" >reports/image.env
echo "build: $BUILD_STAGING_REF staged (digest $digest)"
