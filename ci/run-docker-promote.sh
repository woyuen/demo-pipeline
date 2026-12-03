#!/bin/sh
# Image promotion execution wrapper (design D1, D2, D5): the merged trivial
# pair — no preparation job, no contract dotenv. The wrapper guards the
# trivial inputs it consumes fail-closed (naming what is missing) and
# audits the complete evidence set in-job, before the copy: every expected
# report exists and is non-empty, and the digest the build recorded equals
# the digest the scan consumed. The provider YAML carries no flags,
# thresholds, or exit-code mapping; the wrapper carries no gate policy of
# its own — only the presence-and-format guards of these inputs.
# Publishes the staged manifest under the immutable `<commit SHA>` tag with
# one registry-to-registry `skopeo copy` (design D2), and verifies the
# promotion preserved the digest: it re-reads the digest the registry
# retains for the promoted tag (skopeo inspect) and fails closed, naming
# both digests, when it differs from the staged digest (a fresh-output
# check: the retained digest exists only at execution). The promoted
# manifest is byte-identical to the scanned one by construction; the
# runtime check does not depend on that.
# The pushed-digest artifacts (reports/pushed-image-digest.txt,
# reports/pushed-image.env) record the digest the registry retained — written
# even when the promotion fails after the registry retained a digest, so a
# failing run leaves the same evidence as a passing one.
# The credentials reach skopeo through the job environment only: the password
# is read on standard input into a job-local authfile (the ephemeral temp
# directory, removed on exit) — never an argument, never a contract.
# Measured on the pinned SKOPEO_IMAGE (the digest-pinned identity lives in
# ci/tool-images.env — refreshed there when upstream re-pushes the tag):
#   - `skopeo copy` between two registry references preserves the manifest
#     digest exactly (local-registry trial: source and promoted digests
#     identical).
#   - A copy addressed to an unreachable registry exits non-zero; a copy with
#     wrong credentials exits non-zero.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

# Fail-closed guards (design D5): the trivial inputs are validated here,
# before any tool runs or the registry is contacted.
: "${IMAGE_DIGEST:?IMAGE_DIGEST is not set (the docker-build job records it)}"
: "${CI_REGISTRY:?CI_REGISTRY is not set (the pipeline provides the registry address)}"
: "${CI_REGISTRY_IMAGE:?CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)}"
: "${CI_REGISTRY_USER:?CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)}"
: "${CI_REGISTRY_PASSWORD:?CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)}"
: "${CI_COMMIT_SHA:?CI_COMMIT_SHA is not set (the pipeline provides the commit under build)}"
. ./ci/lib.sh
if ! require_sha256_digest IMAGE_DIGEST "$IMAGE_DIGEST"; then
  exit 1
fi
if [ "${#CI_COMMIT_SHA}" -ne 40 ] \
  || [ -n "$(printf '%s' "$CI_COMMIT_SHA" | tr -d '0-9a-f')" ]; then
  echo "promote: malformed commit: CI_COMMIT_SHA is not a git sha ('$CI_COMMIT_SHA')" >&2
  exit 1
fi

# The in-job evidence audit (the merged promotion pair): before the copy,
# every expected report must exist and be non-empty, and the digest the
# build recorded must equal the digest the scan consumed.
evidence_reports="\
reports/semgrep.sarif \
reports/kingfisher.sarif \
reports/grype-sca.sarif \
reports/trivy-iac.sarif \
reports/sbom.spdx.json \
reports/sbom.cdx.json \
reports/sbom.syft.json \
reports/grype.json \
reports/grype.cdx.json \
reports/grype.sarif \
reports/vex.openvex.json \
reports/cbom.cdx.json \
reports/cosign.pub \
reports/cosign-sbom-spdx.bundle.json \
reports/cosign-sbom-cdx.bundle.json \
reports/cosign-vex.bundle.json \
reports/cosign-cbom.bundle.json \
reports/image-digest.txt \
"
for report in $evidence_reports; do
  if [ ! -s "$report" ]; then
    echo "promote: the evidence set is incomplete: '$report' is missing or empty" >&2
    exit 1
  fi
done
recorded=$(tr -d '[:space:]' <reports/image-digest.txt)
if [ "$recorded" != "$IMAGE_DIGEST" ]; then
  echo "promote: digest mismatch: the build recorded $recorded, the scan consumed $IMAGE_DIGEST" >&2
  exit 1
fi

published="$CI_REGISTRY_IMAGE:$CI_COMMIT_SHA"
staged="$CI_REGISTRY_IMAGE@$IMAGE_DIGEST"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Authenticate with the ephemeral per-job credentials: the password reaches
# skopeo on standard input and lands only in this job's authfile.
if ! printf '%s' "$CI_REGISTRY_PASSWORD" | skopeo login --username "$CI_REGISTRY_USER" --password-stdin --authfile "$tmp/auth.json" "$CI_REGISTRY"; then
  echo "promote: registry authentication failed for '$CI_REGISTRY'" >&2
  exit 1
fi

# One registry-to-registry copy: the source is the staged digest, so a
# staging tag moved by a concurrent pipeline cannot change what is promoted.
if ! skopeo copy --src-authfile "$tmp/auth.json" --dest-authfile "$tmp/auth.json" "docker://$staged" "docker://$published"; then
  echo "promote: copying '$staged' to '$published' failed" >&2
  exit 1
fi

# The fresh-output check: re-read what the registry retains for the tag the
# promotion just published.
if ! retained=$(skopeo inspect --authfile "$tmp/auth.json" --format '{{.Digest}}' "docker://$published"); then
  echo "promote: reading the retained digest of '$published' failed" >&2
  exit 1
fi

if [ -n "$retained" ]; then
  # Evidence either way: the registry retained this digest for the promoted
  # tag, so a failing promotion records it too.
  mkdir -p reports
  printf '%s\n' "$retained" >reports/pushed-image-digest.txt
  printf 'PUSHED_IMAGE_DIGEST=%s\n' "$retained" >reports/pushed-image.env
fi

if [ "$retained" != "$IMAGE_DIGEST" ]; then
  echo "promote: digest mismatch: the registry retained $retained for '$published', the scan consumed $IMAGE_DIGEST" >&2
  exit 1
fi

echo "promote: $published published (digest $retained)"
