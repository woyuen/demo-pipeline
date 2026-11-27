#!/bin/sh
# Image build script (design D1, D2, D3): builds the production image from
# the repository Dockerfile with buildah (no daemon), pushes it to the
# project registry under the `staging` tag, and records the digest the
# registry retained for that push in two report artifacts:
#   reports/image-digest.txt  the bare sha256 digest
#   reports/image.env         IMAGE_DIGEST=<digest> (dotenv artifact)
# The staging push is the pipeline's handoff to the scan; the final
# <commit SHA> reference is created only by ci/docker-promote.sh after the
# scan passed. The recorded digest is read from the push result
# (--digestfile) — the identity the registry retains — never from the local
# build record, whose digest buildah mutates on copy.
# Inputs (all required, provided by the pipeline):
#   CI_REGISTRY            registry address, the login target
#   CI_REGISTRY_IMAGE      full image path, the push destination
#   CI_REGISTRY_USER       per-job ephemeral registry user
#   CI_REGISTRY_PASSWORD   per-job ephemeral registry password (stdin only)
# The job sets the buildah storage environment (STORAGE_DRIVER and a
# project-scoped storage/run-root, design D4); this script owns the
# build-and-stage step only. It fails closed, naming the missing
# prerequisite, when any input is missing, when the Dockerfile or the build
# tool is absent, when the build, the login or the push fails, or when the
# push reports no sha256 digest — and writes neither artifact on any failure.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
. ./ci/lib.sh

# Prerequisites first: nothing runs, and nothing is built, without them.
registry=${CI_REGISTRY:-}
image_path=${CI_REGISTRY_IMAGE:-}
user=${CI_REGISTRY_USER:-}
password=${CI_REGISTRY_PASSWORD:-}
if [ -z "$registry" ]; then
  echo "build: CI_REGISTRY is not set (the pipeline provides the registry address)" >&2
  exit 1
fi
if [ -z "$image_path" ]; then
  echo "build: CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)" >&2
  exit 1
fi
if [ -z "$user" ]; then
  echo "build: CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)" >&2
  exit 1
fi
if [ -z "$password" ]; then
  echo "build: CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)" >&2
  exit 1
fi
if [ ! -f Dockerfile ]; then
  echo "build: no Dockerfile at the repository root ('$PWD/Dockerfile')" >&2
  exit 1
fi
require_cmd buildah || exit 1

staging="$image_path:staging"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

# Build from the repository Dockerfile into the job's buildah storage.
buildah build -t "$staging" -f Dockerfile .

# Authenticate with the ephemeral per-job credentials: the password reaches
# buildah on standard input and nowhere else.
if ! printf '%s' "$password" | buildah login --password-stdin -u "$user" "$registry"; then
  echo "build: registry authentication failed for '$registry'" >&2
  exit 1
fi

# Stage the image: the pipeline's handoff to the scan. --digestfile captures
# the digest the registry retained for the pushed manifest.
if ! buildah push --digestfile "$tmp" "$staging" "docker://$staging"; then
  echo "build: staging push of '$staging' failed" >&2
  exit 1
fi

digest=$(tr -d '[:space:]' <"$tmp")
if ! printf '%s\n' "$digest" | grep -Eq '^sha256:[0-9a-f]{64}$'; then
  echo "build: the staging push reported no sha256 digest ('$digest')" >&2
  exit 1
fi

mkdir -p reports
printf '%s\n' "$digest" >reports/image-digest.txt
printf 'IMAGE_DIGEST=%s\n' "$digest" >reports/image.env
echo "build: $staging staged (digest $digest)"
