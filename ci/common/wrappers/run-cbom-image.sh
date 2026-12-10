#!/bin/sh
# CBOMkit-theia execution wrapper (design D4): the merged trivial pair for
# the image CBOM pass — no preparation job, no contract dotenv. The wrapper
# guards the trivial inputs it consumes fail-closed (naming what is missing,
# the recorded digest validated as a sha256 identity) and composes the
# invocation itself: the staged digest is the only address, the document is
# theia's stdout redirect, never a tag and never a rebuilt image.
# Theia logs its failure and exits 0 (its documented silent-failure mode),
# so the wrapper never trusts the exit code alone: the fresh-output check
# fails closed on a missing or empty document. The per-job registry
# credentials reach the tool through a job-local DOCKER_CONFIG auth file —
# created before the run, removed on exit; the password is in no argument,
# no log line, no contract, no artifact.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"

# Fail-closed guards: the trivial inputs are validated here, before any
# tool runs or the registry is contacted.
: "${IMAGE_DIGEST:?IMAGE_DIGEST is not set (the docker-build job records it)}"
: "${CI_REGISTRY:?CI_REGISTRY is not set (the pipeline provides the registry address)}"
: "${CI_REGISTRY_IMAGE:?CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)}"
: "${CI_REGISTRY_USER:?CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)}"
: "${CI_REGISTRY_PASSWORD:?CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)}"
# The tool path is a fact of the pinned image (measured 2026-12-02: theia
# lives at /app/cbomkit-theia, the image's entrypoint, off the shell's
# PATH): the adapter pins it, the wrapper only consumes it and fails
# closed, naming the variable, when it is missing.
: "${CBOMKIT_THEIA_BIN:?CBOMKIT_THEIA_BIN is not set (the cbom-image job pins the tool path of the CBOMKIT_THEIA image)}"
if ! command -v "$CBOMKIT_THEIA_BIN" >/dev/null 2>&1; then
  echo "cbom-image: the cbomkit-theia tool is not available ('$CBOMKIT_THEIA_BIN')" >&2
  exit 1
fi
. ./ci/common/tools/lib.sh
if ! require_sha256_digest IMAGE_DIGEST "$IMAGE_DIGEST"; then
  exit 1
fi

# The job-local credential file: the password reaches the tool only here,
# and the directory is gone when the pass ends.
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf '{"auths":{"%s":{"username":"%s","password":"%s"}}}\n' \
  "$CI_REGISTRY" "$CI_REGISTRY_USER" "$CI_REGISTRY_PASSWORD" >"$tmp/config.json"

mkdir -p reports
if ! DOCKER_CONFIG="$tmp" \
  "$CBOMKIT_THEIA_BIN" image "$CI_REGISTRY_IMAGE@$IMAGE_DIGEST" \
  >reports/cbom.image.cdx.json; then
  echo "cbom-image: the image CBOM scan failed for '$CI_REGISTRY_IMAGE@$IMAGE_DIGEST' (could not fetch the image or the scan errored)" >&2
  exit 1
fi

# Theia's silent-failure mode: exit 0 with no document is a failed pass.
if [ ! -s reports/cbom.image.cdx.json ] \
  || ! grep -q '[^[:space:]]' reports/cbom.image.cdx.json; then
  echo "cbom-image: the image CBOM document was not written ('reports/cbom.image.cdx.json' missing or empty)" >&2
  exit 1
fi

echo "cbom-image: the image CBOM for $CI_REGISTRY_IMAGE@$IMAGE_DIGEST is in reports/cbom.image.cdx.json"
