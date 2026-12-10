#!/bin/sh
# Syft catalogue execution wrapper (design D2, D5): the merged trivial
# pair — no preparation job, no contract dotenv. The wrapper guards the
# trivial inputs it consumes fail-closed (naming what is missing, the
# recorded digest validated as a sha256 identity) and composes the
# catalogue argv itself: the staged digest and the three documented
# outputs (the evidence layout is frozen). The provider YAML carries no
# flags, thresholds, or exit-code mapping; the wrapper carries no gate
# policy of its own.
# One Syft catalogue pass over the staged digest — the only address (D5),
# a bare registry reference (syft's own scheme: its `docker:` scheme means
# the local Docker daemon, which the job never has) —
# producing both CRA-recognised formats and the native Syft document (the
# catalogue the vex preparation's matcher consumes, so the matcher never
# contacts the registry). The credentials reach Syft through its documented
# environment variables — plumbing, not validation. The verdict is Syft's
# exit code; the SBOM documents are validated by the consuming preparation.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"

# Fail-closed guards (design D5): the trivial inputs are validated here,
# before any tool runs or the registry is contacted.
: "${IMAGE_DIGEST:?IMAGE_DIGEST is not set (the docker-build job records it)}"
: "${CI_REGISTRY:?CI_REGISTRY is not set (the pipeline provides the registry address)}"
: "${CI_REGISTRY_IMAGE:?CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)}"
: "${CI_REGISTRY_USER:?CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)}"
: "${CI_REGISTRY_PASSWORD:?CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)}"
. ./ci/common/tools/lib.sh
if ! require_sha256_digest IMAGE_DIGEST "$IMAGE_DIGEST"; then
  exit 1
fi

mkdir -p reports
exec env \
  SYFT_REGISTRY_AUTH_AUTHORITY="$CI_REGISTRY" \
  SYFT_REGISTRY_AUTH_USERNAME="$CI_REGISTRY_USER" \
  SYFT_REGISTRY_AUTH_PASSWORD="$CI_REGISTRY_PASSWORD" \
  syft "$CI_REGISTRY_IMAGE@$IMAGE_DIGEST" \
    -o spdx-json=reports/sbom.spdx.json \
    -o cyclonedx-json=reports/sbom.cdx.json \
    -o syft-json=reports/sbom.syft.json
