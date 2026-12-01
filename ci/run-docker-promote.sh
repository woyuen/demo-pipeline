#!/bin/sh
# Image promotion execution wrapper (design D1, D2, D5): consumes the
# contract the preparation wrote (PROMOTE_REGISTRY, PROMOTE_IMAGE_PATH,
# PROMOTE_STAGED_REF, PROMOTE_STAGED_DIGEST, PROMOTE_PUBLISHED_TAG) and
# holds no validation of its own — no sed extraction, no format grep: the
# staged digest arrives as its own contract value.
# Fetches the staged image by digest, publishes it under the immutable
# `<commit SHA>` tag, and verifies the promotion preserved the digest: it
# re-reads the digest the registry retains for the promoted tag
# (--digestfile) and fails closed, naming both digests, when it differs from
# the staged digest (a fresh-output check: the retained digest exists only
# at execution). The promoted manifest is byte-identical to the scanned
# one by construction; the runtime check does not depend on that.
# The pushed-digest artifacts (reports/pushed-image-digest.txt,
# reports/pushed-image.env) record the digest the registry retained — written
# even when the promotion fails after the registry retained a digest, so a
# failing run leaves the same evidence as a passing one.
# The credentials reach buildah through the job environment (the password on
# standard input) and nowhere else.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

published="$PROMOTE_IMAGE_PATH:$PROMOTE_PUBLISHED_TAG"
tmp=$(mktemp)
trap 'rm -f "$tmp"' EXIT

# Authenticate with the ephemeral per-job credentials: the password reaches
# buildah on standard input and nowhere else.
if ! printf '%s' "$CI_REGISTRY_PASSWORD" | buildah login --password-stdin -u "$CI_REGISTRY_USER" "$PROMOTE_REGISTRY"; then
  echo "promote: registry authentication failed for '$PROMOTE_REGISTRY'" >&2
  exit 1
fi

# Fetch the staged image by digest, then publish it under the commit tag.
if ! buildah pull "docker://$PROMOTE_STAGED_REF"; then
  echo "promote: fetching the staged image '$PROMOTE_STAGED_REF' failed" >&2
  exit 1
fi
if ! buildah push --digestfile "$tmp" "$PROMOTE_STAGED_REF" "docker://$published"; then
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

if [ "$retained" != "$PROMOTE_STAGED_DIGEST" ]; then
  echo "promote: digest mismatch: the registry retained $retained for '$published', the scan consumed $PROMOTE_STAGED_DIGEST" >&2
  exit 1
fi

echo "promote: $published published (digest $retained)"
