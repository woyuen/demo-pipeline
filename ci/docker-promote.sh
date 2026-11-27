#!/bin/sh
# Image promotion script (design D1, D2, D3): fetches the staged image by
# digest, publishes it under the immutable `<commit SHA>` tag, and verifies
# the promotion preserved the digest: it re-reads the digest the registry
# retains for the promoted tag (--digestfile) and fails closed, naming both
# digests, when it differs from the scanned digest. The promoted manifest is
# byte-identical to the scanned one by construction; the runtime check does
# not depend on that.
# The pushed-digest artifacts (reports/pushed-image-digest.txt,
# reports/pushed-image.env) record the digest the registry retained — written
# even when the promotion fails after the registry retained a digest, so a
# failing run leaves the same evidence as a passing one.
# Inputs (all required, provided by the pipeline):
#   IMAGE_DIGEST           the scanned digest (reports/image.env, a dotenv
#                          artifact)
#   CI_REGISTRY            registry address, the login target
#   CI_REGISTRY_IMAGE      registry image path, the fetch and push destination
#   CI_REGISTRY_USER       per-job ephemeral registry user
#   CI_REGISTRY_PASSWORD   per-job ephemeral registry password (stdin only)
#   CI_COMMIT_SHA          the commit under build, the published tag
# The job sets the buildah storage environment (STORAGE_DRIVER and a
# project-scoped storage/run-root, design D4); this script owns the promotion
# step only. It fails closed, naming the missing prerequisite, when any input
# is missing, when the login, the fetch or the push fails, or when the push
# reports no sha256 digest.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
. ./ci/lib.sh

digest=${IMAGE_DIGEST:-}
if [ -z "$digest" ]; then
  echo "promote: IMAGE_DIGEST is not set (the docker-build job records it)" >&2
  exit 1
fi
registry=${CI_REGISTRY:-}
if [ -z "$registry" ]; then
  echo "promote: CI_REGISTRY is not set (the pipeline provides the registry address)" >&2
  exit 1
fi
image_path=${CI_REGISTRY_IMAGE:-}
if [ -z "$image_path" ]; then
  echo "promote: CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)" >&2
  exit 1
fi
user=${CI_REGISTRY_USER:-}
if [ -z "$user" ]; then
  echo "promote: CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)" >&2
  exit 1
fi
password=${CI_REGISTRY_PASSWORD:-}
if [ -z "$password" ]; then
  echo "promote: CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)" >&2
  exit 1
fi
commit=${CI_COMMIT_SHA:-}
if [ -z "$commit" ]; then
  echo "promote: CI_COMMIT_SHA is not set (the pipeline provides the commit under build)" >&2
  exit 1
fi
require_cmd buildah || exit 1

staged="$image_path@$digest"
published="$image_path:$commit"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

# Authenticate with the ephemeral per-job credentials: the password reaches
# buildah on standard input and nowhere else.
if ! printf '%s' "$password" | buildah login --password-stdin -u "$user" "$registry"; then
  echo "promote: registry authentication failed for '$registry'" >&2
  exit 1
fi

# Fetch the staged image by digest, then publish it under the commit tag.
if ! buildah pull "docker://$staged"; then
  echo "promote: fetching the staged image '$staged' failed" >&2
  exit 1
fi
if ! buildah push --digestfile "$tmp" "$staged" "docker://$published"; then
  echo "promote: pushing '$published' failed" >&2
  exit 1
fi

retained=$(tr -d '[:space:]' <"$tmp")
if [ -n "$retained" ]; then
  # Evidence either way: the registry retained this digest for the promoted
  # tag, so a failing promotion records it too.
  mkdir -p reports
  printf '%s\n' "$retained" >reports/pushed-image-digest.txt
  printf 'PUSHED_IMAGE_DIGEST=%s\n' "$retained" >reports/pushed-image.env
fi

if ! printf '%s\n' "$retained" | grep -Eq '^sha256:[0-9a-f]{64}$'; then
  echo "promote: the promotion reported no sha256 digest ('$retained')" >&2
  exit 1
fi
if [ "$retained" != "$digest" ]; then
  echo "promote: digest mismatch: the registry retained $retained for '$published', the scan consumed $digest" >&2
  exit 1
fi

echo "promote: $published published (digest $retained)"
