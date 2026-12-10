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
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Authenticate with the ephemeral per-job credentials: the password reaches
# regctl on standard input and lands only in this job's local regctl
# configuration (the ephemeral temp directory, removed on exit).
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

# The verification key publication (prune-transient-artifacts, design
# D4): the promotion — the pipeline's only publisher — pushes the audited
# public key into the same registry as an OCI artifact whose subject is
# the staged digest, before the copy, so no `<commit SHA>` tag is ever
# published without its verification key in the registry. The verification
# of the registry's signature and attestations then depends on no CI
# artifact: the key is retrievable with registry credentials alone, for as
# long as the registry holds the image.
# Source-level verification, recorded (regctl 0.12.0,
# cmd/regctl/artifact.go of the pinned release):
#   - `artifact put` (alias `push`) takes `--artifact-type`, `--file` and
#     `--subject`; with no positional reference the artifact manifest is
#     pushed by digest into the subject's repository, and the subject
#     descriptor is resolved through a manifest head (require-digest) on
#     the staged digest reference;
#   - `artifact get --subject <ref> --filter-artifact-type <type>`
#     resolves the referrer by artifact type and writes the artifact's
#     layer content to standard output.
# The subject linkage is the durable proof of identity: the key artifact
# attaches to the digest the scan consumed, not to a mutable tag.
# The layer's media type is a registry-allowlisted standard type (measured
# 2026-12-10: the GitLab Container Registry validates every media type in a
# manifest against its list and rejected the custom artifact type carried
# on the layer — MANIFEST_INVALID, unknown media type — while the
# manifest's artifactType field is not the blocker: the CBOM attestation's
# custom URI type passed the same registry). The key's identity stays the
# artifact type; the layer's label is transport — the fetched-back bytes
# are the key, byte for byte, whatever the label.
KEY_ARTIFACT_TYPE="application/vnd.demo-pipeline.cosign.pub"
KEY_LAYER_MEDIA_TYPE="application/vnd.oci.image.layer.v1.tar+gzip"
if ! regctl artifact put \
  --artifact-type "$KEY_ARTIFACT_TYPE" \
  --file-media-type "$KEY_LAYER_MEDIA_TYPE" \
  --file reports/cosign.pub \
  --subject "$staged"; then
  echo "promote: pushing the verification key (reports/cosign.pub, subject $staged) failed" >&2
  exit 1
fi

# The fresh-output check the promotion already applies to the retained
# digest, applied to the key: fetch the key artifact back and compare it
# byte for byte with the audited key; a missing, empty, or differing fetch
# exits non-zero before the copy.
if ! regctl artifact get \
  --subject "$staged" \
  --filter-artifact-type "$KEY_ARTIFACT_TYPE" >"$tmp/key-fetched"; then
  echo "promote: fetching the verification key back from '$staged' failed" >&2
  exit 1
fi
if [ ! -s "$tmp/key-fetched" ]; then
  echo "promote: the fetched verification key is empty" >&2
  exit 1
fi
if ! cmp -s reports/cosign.pub "$tmp/key-fetched"; then
  echo "promote: the fetched verification key differs from the audited reports/cosign.pub" >&2
  exit 1
fi
echo "promote: verification key published and verified (subject $staged)"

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
