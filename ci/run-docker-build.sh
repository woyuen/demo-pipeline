#!/bin/sh
# Image build execution wrapper (design D1, D2, D5): consumes the contract
# the preparation wrote (BUILD_REGISTRY, BUILD_STAGING_REF) and holds no
# validation of its own — the registry variables and the Dockerfile are the
# preparation's; the provider YAML carries no flags, thresholds, or
# exit-code mapping of its own.
# Builds the production image from the repository Dockerfile with buildah
# (no daemon), pushes it to the project registry under the `staging` tag,
# and records the digest the registry retained for that push in two report
# artifacts:
#   reports/image-digest.txt  the bare sha256 digest
#   reports/image.env         IMAGE_DIGEST=<digest> (dotenv artifact)
# The staging push is the pipeline's handoff to the scan; the final
# <commit SHA> reference is created only by ci/run-docker-promote.sh after
# the scan passed. The recorded digest is read from the push result
# (--digestfile) — the identity the registry retains — never from the local
# build record, whose digest buildah mutates on copy. The push result is
# recorded verbatim: a malformed digest is rejected by the consuming
# preparations (the container scan and the promotion), naming IMAGE_DIGEST.
# The credentials reach buildah through the job environment (the password on
# standard input) and nowhere else.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

# Build from the repository Dockerfile into the job's buildah storage.
buildah build -t "$BUILD_STAGING_REF" -f Dockerfile .

# Authenticate with the ephemeral per-job credentials: the password reaches
# buildah on standard input and nowhere else.
if ! printf '%s' "$CI_REGISTRY_PASSWORD" | buildah login --password-stdin -u "$CI_REGISTRY_USER" "$BUILD_REGISTRY"; then
  echo "build: registry authentication failed for '$BUILD_REGISTRY'" >&2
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
