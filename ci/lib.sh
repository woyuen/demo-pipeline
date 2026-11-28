# Shared helpers for the provider-agnostic gate scripts under ci/.
# Sourced, never executed. POSIX shell only. A container runtime and pinned
# image references are prerequisites, not optional features: every helper
# fails with a message naming what is missing.

# Repository root, resolved from the entry script that sources this file.
CI_REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)

# Default location of the single source of image identity (design D9).
CI_TOOL_IMAGES_FILE="${CI_TOOL_IMAGES_FILE:-$CI_REPO_ROOT/ci/tool-images.env}"

# require_cmd NAME
# Fails (returns 1) when NAME is not an available command, naming it.
require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "missing prerequisite: command '$1' is not available" >&2
    return 1
  fi
}

# require_digest REFERENCE LABEL
# Validates REFERENCE as an immutable image identity: a tag plus a sha256
# digest (`...:tag@sha256:<64 lowercase hex>`). Fails, naming LABEL, when the
# reference is empty, a bare tag, or otherwise malformed.
require_digest() {
  _ref=${1:-}
  _label=${2:-image reference}
  if [ -z "$_ref" ]; then
    echo "missing pinned image: $_label" >&2
    return 1
  fi
  case $_ref in
    *'${'*)
      echo "unresolved pinned image for $_label: '$_ref'" >&2
      return 1
      ;;
  esac
  if ! printf '%s\n' "$_ref" | grep -Eq ':[^/@[:space:]]+@sha256:[0-9a-f]{64}$'; then
    echo "malformed pinned image for $_label: '$_ref' (expected ...:tag@sha256:<64 hex>, bare tags are rejected)" >&2
    return 1
  fi
}

# image_for NAME
# Reads NAME_IMAGE (for example SEMGREP_IMAGE) from the pinned image file and
# prints the reference. Fails, naming the entry, when the file, the entry, or
# its digest is missing or malformed.
image_for() {
  _name=$1
  _var=${_name}_IMAGE
  if [ ! -f "$CI_TOOL_IMAGES_FILE" ]; then
    echo "missing pinned image file: $CI_TOOL_IMAGES_FILE" >&2
    return 1
  fi
  _ref=$(grep -E "^${_var}=" "$CI_TOOL_IMAGES_FILE" | tail -n 1 | cut -d= -f2-)
  if ! require_digest "$_ref" "$_var (ci/tool-images.env)"; then
    return 1
  fi
  printf '%s\n' "$_ref"
}

# tool_version NAME
# Reads NAME_VERSION (for example SYFT_VERSION) from ci/tool-versions.list and
# prints it. Fails, naming the entry, when the file or the entry is missing,
# or the value is malformed (a release version is digits separated by dots).
tool_version() {
  _name=$1
  _var=${_name}_VERSION
  _file=$CI_REPO_ROOT/ci/tool-versions.list
  if [ ! -f "$_file" ] || [ ! -r "$_file" ]; then
    echo "missing tool version file: $_file" >&2
    return 1
  fi
  _v=$(grep -E "^${_var}=" "$_file" | tail -n 1 | cut -d= -f2-)
  if [ -z "$_v" ]; then
    echo "missing tool version: $_var in ci/tool-versions.list" >&2
    return 1
  fi
  if ! printf '%s\n' "$_v" | grep -Eq '^[0-9]+(\.[0-9]+)*$'; then
    echo "malformed tool version for $_var in ci/tool-versions.list: '$_v'" >&2
    return 1
  fi
  printf '%s\n' "$_v"
}

# --- Trivy gate helpers (design D1, D2, D5, D6) ----------------------------

# TRIVY_BLOCKING_SEVERITY: the severities whose findings block, shared by both
# Trivy gates (D2). The pipeline may override it; the gate scripts never do.
TRIVY_BLOCKING_SEVERITY="${TRIVY_BLOCKING_SEVERITY:-CRITICAL,HIGH}"

# TRIVY_SKIP_DIRS: directories that are never repository source — version
# control internals, installed dependencies and package stores, the tooling
# caches (the downloaded Semgrep rule set, the Trivy database) and generated
# outputs. Both gates skip them, so a third-party rule fixture or a scanner
# report can never pose as the configuration or the dependency graph being
# scanned (design D4). One --skip-dirs argument, comma-separated.
TRIVY_SKIP_DIRS=".git,node_modules,.pnpm-store,.trivycache,.semgrep-cache*,dist,coverage,reports"

# trivy_ignore_file
# Prints the path of the committed ignore file (D5), which every scan is
# given explicitly with --ignorefile. A missing or unreadable file fails the
# gate closed instead of scanning unfiltered; an empty file is valid (it
# means nothing is ignored).
trivy_ignore_file() {
  _ignore=$CI_REPO_ROOT/.trivyignore
  if [ ! -f "$_ignore" ] || [ ! -r "$_ignore" ]; then
    echo "trivy: missing or unreadable ignore file '$_ignore'" >&2
    return 1
  fi
  printf '%s\n' "$_ignore"
}

# trivy_vex_args
# Prints the --vex argument pair when VEX_FILE is set (D6): its statements
# justify findings and must reach every pass. A configured path that does not
# exist fails closed, so a typo cannot silently disable the justification.
# Prints nothing when VEX_FILE is unset.
trivy_vex_args() {
  if [ -n "${VEX_FILE:-}" ]; then
    if [ ! -f "$VEX_FILE" ] || [ ! -r "$VEX_FILE" ]; then
      echo "trivy: configured VEX_FILE '$VEX_FILE' does not exist or is unreadable" >&2
      return 1
    fi
    printf '%s\n%s\n' --vex "$VEX_FILE"
  fi
}

# trivy_verdict RC LABEL
# Classifies a verdict-pass exit code (D1): 0 is clean, 1 means a blocking
# finding, and anything else is a scan error that blocks in every mode.
# Prints the classification word ("clean", "blocking" or "error"); a scan
# error is reported on stderr, naming LABEL.
trivy_verdict() {
  case ${1:-} in
    0) printf 'clean\n' ;;
    1) printf 'blocking\n' ;;
    *)
      echo "trivy: $2 exited with code ${1:-unknown} (scan error)" >&2
      printf 'error\n'
      ;;
  esac
}

# trivy_require_report REPORT LABEL
# Fails when REPORT is missing or empty, naming it (D1): a run that produced
# a verdict but no report has no evidence and must not pass.
trivy_require_report() {
  if [ ! -s "$1" ]; then
    echo "trivy: $2 was not written ('$1')" >&2
    return 1
  fi
}
