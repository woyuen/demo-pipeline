#!/bin/sh
# Digest guard (design D9): validates that every image reference the build and
# the scanners rely on is an immutable identity — tag plus sha256 digest.
#
# Validates both sources of image identity:
#   1. every entry in ci/tool-images.env (NODE_IMAGE, SEMGREP_IMAGE, ...)
#   2. every FROM line in the Dockerfile, including ARG pins referenced there
#
# The pipeline's own `image:` lines are covered by the repository-owned Semgrep
# rule (ci/semgrep/pipeline-images.yml) through ci/sast.sh, not here.
#
# Fails closed: a missing file, a missing or malformed entry, or a bare tag is
# an error, never a warning. Paths can be overridden for testing:
#   CI_TOOL_IMAGES_FILE=<file> DOCKERFILE_PATH=<file> ci/check-digests.sh
set -eu

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
. "$REPO_ROOT/ci/lib.sh"

DOCKERFILE_PATH="${DOCKERFILE_PATH:-$REPO_ROOT/Dockerfile}"
status=0

# --- 1. Pinned image file -------------------------------------------------
if [ ! -f "$CI_TOOL_IMAGES_FILE" ]; then
  echo "missing pinned image file: $CI_TOOL_IMAGES_FILE" >&2
  status=1
else
  entries=0
  while IFS= read -r line || [ -n "$line" ]; do
    case $line in
      '' | '#'*) continue ;;
    esac
    entries=$((entries + 1))
    key=${line%%=*}
    value=${line#*=}
    if [ "$key" = "$line" ] || [ -z "$key" ] || [ "$value" = "$line" ]; then
      echo "malformed entry in ci/tool-images.env: '$line' (expected NAME=tag@sha256:<64 hex>)" >&2
      status=1
      continue
    fi
    require_digest "$value" "$key (ci/tool-images.env)" || status=1
  done <"$CI_TOOL_IMAGES_FILE"
  if [ "$entries" -eq 0 ]; then
    echo "no pinned images in $CI_TOOL_IMAGES_FILE" >&2
    status=1
  fi
  for required in NODE_IMAGE SEMGREP_IMAGE KINGFISHER_IMAGE TRIVY_IMAGE BUILDAH_IMAGE ALPINE_IMAGE; do
    if ! grep -qE "^${required}=" "$CI_TOOL_IMAGES_FILE"; then
      echo "missing pinned image entry: $required in ci/tool-images.env" >&2
      status=1
    fi
  done
fi

# --- 2. Dockerfile FROM lines ---------------------------------------------
if [ ! -f "$DOCKERFILE_PATH" ]; then
  echo "missing Dockerfile: $DOCKERFILE_PATH" >&2
  status=1
else
  from_lines=$(grep -Ei '^[[:space:]]*FROM[[:space:]]' "$DOCKERFILE_PATH" 2>/dev/null || true)
  if [ -z "$from_lines" ]; then
    echo "no FROM line found in $DOCKERFILE_PATH" >&2
    status=1
  else
    # Collect ARG defaults so FROM ${VAR} pins can be resolved and checked.
    arg_lines=$(grep -Ei '^[[:space:]]*ARG[[:space:]]' "$DOCKERFILE_PATH" 2>/dev/null || true)
    while IFS= read -r line; do
      [ -z "$line" ] && continue
      # The image reference is the first token after FROM that is not a flag.
      ref=$(printf '%s\n' "$line" | awk '{for(i=2;i<=NF;i++){if($i !~ /^--/){print $i; exit}}}')
      label="Dockerfile FROM line: $line"
      case $ref in
        '${'*'}' | '$'*)
          var=$(printf '%s' "$ref" | sed -E 's/^\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?.*/\1/')
          default=$(printf '%s\n' "$arg_lines" | grep -E "^[[:space:]]*ARG[[:space:]]+$var=" | sed -E "s/^[[:space:]]*ARG[[:space:]]+$var=//" | tail -n 1)
          if [ -z "$default" ]; then
            echo "unresolvable FROM reference in Dockerfile: '$line' (no ARG default for $var)" >&2
            status=1
            continue
          fi
          ref=$default
          label="Dockerfile ARG pin $var (used by '$line')"
          ;;
      esac
      require_digest "$ref" "$label" || status=1
    done <<EOF
$from_lines
EOF
  fi
fi

if [ "$status" -ne 0 ]; then
  echo "digest check failed: every image reference must be tag@sha256:<64 hex>" >&2
fi
exit "$status"
