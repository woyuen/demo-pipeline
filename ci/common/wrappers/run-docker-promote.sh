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
# one registry-to-registry `regctl image copy` (design D2 of the regctl
# change), and verifies the promotion preserved the digest: it re-reads the
# digest the registry retains for the promoted tag (regctl manifest get)
# and fails closed, naming both digests, when it differs from the staged
# digest (a fresh-output check: the retained digest exists only at
# execution). The promoted manifest is byte-identical to the scanned one by
# construction; the runtime check does not depend on that.
# The pushed-digest artifacts (reports/pushed-image-digest.txt,
# reports/pushed-image.env) record the digest the registry retained — written
# even when the promotion fails after the registry retained a digest, so a
# failing run leaves the same evidence as a passing one.
# The credentials reach regctl through the job environment only: the password
# is read on standard input (regctl registry login --pass-stdin) into this
# job's local regctl configuration under the ephemeral temp directory
# (REGCTL_CONFIG, removed on exit) — never an argument, never a contract.
# The registry calls were verified against regctl 0.12.0 (the pinned
# REGCTL_VERSION): `registry login`, `image copy` and `manifest get` accept
# exactly these flags, and the key publication's `artifact put` /
# `artifact get` accept exactly the flags used below (the release's
# cmd/regctl and cmd/regctl/artifact.go sources). Measured on the
# local-registry trial (README, "Image format verification trial"):
#   - `regctl image copy` between two registry references preserves the
#     manifest digest exactly (source and promoted digests identical).
#   - A copy addressed to an unreachable registry exits non-zero; a copy
#     with wrong credentials exits non-zero.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"

# Fail-closed guards (design D5): the trivial inputs are validated here,
# before any tool runs or the registry is contacted.
: "${IMAGE_DIGEST:?IMAGE_DIGEST is not set (the docker-build job records it)}"
: "${CI_REGISTRY:?CI_REGISTRY is not set (the pipeline provides the registry address)}"
: "${CI_REGISTRY_IMAGE:?CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)}"
: "${CI_REGISTRY_USER:?CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)}"
: "${CI_REGISTRY_PASSWORD:?CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)}"
: "${CI_COMMIT_SHA:?CI_COMMIT_SHA is not set (the pipeline provides the commit under build)}"
. ./ci/common/tools/lib.sh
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

# Authenticate with the ephemeral per-job credentials: the password reaches
# regctl on standard input and lands only in this job's local regctl
# configuration (an ephemeral temp directory, removed on exit).
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# The TLS mode of the endpoint is the local emulation's declared
# accommodation (the buildah insecure-registries conf's regctl twin,
# measured 2026-12-10: regctl refuses a plain-HTTP loopback registry with
# "server gave HTTP response to HTTPS client"): the local entry passes
# CI_REGISTRY_TLS_DISABLED=true and the wrapper configures the endpoint
# before the login. The platform sets no such variable — its registries
# are HTTPS and keep regctl's default transport.
REGCTL_CONFIG="$tmp/regctl.json"
export REGCTL_CONFIG
if [ "${CI_REGISTRY_TLS_DISABLED:-false}" = "true" ]; then
  if ! regctl registry set "$CI_REGISTRY" --tls disabled; then
    echo "promote: configuring the plaintext registry '$CI_REGISTRY' failed" >&2
    exit 1
  fi
fi
if ! printf '%s' "$CI_REGISTRY_PASSWORD" | regctl registry login "$CI_REGISTRY" --user "$CI_REGISTRY_USER" --pass-stdin; then
  echo "promote: registry authentication failed for '$CI_REGISTRY'" >&2
  exit 1
fi

# The verification key publication (design D4, amended twice 2026-12-10):
# the audited key goes to the registry under a tag naming the staged digest —
# the tag scheme, not the referrers route: the GitLab Container Registry
# validates every media type in a manifest against its allowlist and
# rejected the custom artifact type twice (as the layer's label, then as
# the manifest's artifactType field — the falco/flux/fleet issues are the
# same class). The third rejection came from the unset field itself:
# with the default manifest media type, regctl builds a config and, when
# both artifactType and the config media type are unset, fills artifactType
# with its default `application/vnd.unknown.config+json` ("using default
# value for artifact-type is not recommended") — a type outside GitLab's
# allowlist, measured MANIFEST_INVALID on the platform run of 2026-12-10.
# Declaring the config's media type — the cosign artifact's shape,
# `application/vnd.oci.image.config.v1+json`, registry-allowlisted — keeps
# artifactType unset and leaves both validated fields absent or
# allowlisted. The identity is the tag: it embeds the digest the key binds
# to.
KEY_TAG="sha256-${IMAGE_DIGEST#sha256:}.cosign-pub"
if ! regctl artifact put \
  --file-media-type application/vnd.oci.image.layer.v1.tar+gzip \
  --config-type application/vnd.oci.image.config.v1+json \
  --file reports/cosign.pub \
  "$CI_REGISTRY_IMAGE:$KEY_TAG"; then
  echo "promote: pushing the verification key ($CI_REGISTRY_IMAGE:$KEY_TAG) failed" >&2
  exit 1
fi

# The fresh-output check the promotion already applies to the retained
# digest, applied to the key: its manifest exists and its layer is the
# audited key, byte for byte — a failed read or differing bytes exit
# non-zero before the copy.
key_manifest=$(regctl manifest get "$CI_REGISTRY_IMAGE:$KEY_TAG" --format raw-body) || {
  echo "promote: the verification key's manifest was not retrievable from '$CI_REGISTRY_IMAGE:$KEY_TAG'" >&2
  exit 1
}
layer_digest=$(printf '%s' "$key_manifest" | sed -n 's/.*"layers":\[[^]]*"digest":"\(sha256:[a-f0-9]*\)".*/\1/p')
if [ -z "$layer_digest" ]; then
  echo "promote: the verification key's manifest carries no layer" >&2
  exit 1
fi
if ! regctl blob get "$CI_REGISTRY_IMAGE" "$layer_digest" >"$tmp/key-fetched"; then
  echo "promote: fetching the verification key back from '$CI_REGISTRY_IMAGE' failed" >&2
  exit 1
fi
if ! cmp -s reports/cosign.pub "$tmp/key-fetched"; then
  echo "promote: the fetched verification key differs from the audited reports/cosign.pub" >&2
  exit 1
fi
echo "promote: verification key published and verified ($CI_REGISTRY_IMAGE:$KEY_TAG)"

# One registry-to-registry copy: the source is the staged digest, so a
# staging tag moved by a concurrent pipeline cannot change what is promoted.
if ! regctl image copy "$staged" "$published"; then
  echo "promote: copying '$staged' to '$published' failed" >&2
  exit 1
fi

# The fresh-output check: re-read what the registry retains for the tag the
# promotion just published (the manifest response names its digest).
if ! retained=$(regctl manifest get "$published" --format '{{printf "%s" .GetDescriptor.Digest}}'); then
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
