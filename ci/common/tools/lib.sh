# Shared helpers for the provider-agnostic gate scripts under ci/common/.
# Sourced, never executed. POSIX shell only. A container runtime and pinned
# image references are prerequisites, not optional features: every helper
# fails with a message naming what is missing.

# Repository root, resolved from the entry script that sources this file.
CI_REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)

# require_sha256_digest NAME VALUE
# Validates VALUE as a sha256 image digest (`sha256:` plus exactly 64
# lowercase hexadecimal characters). Fails, naming NAME, otherwise. This is
# the merged trivial pairs' guard (design D5) for the recorded digests they
# consume: a malformed digest never reaches a registry reference.
require_sha256_digest() {
  _name=$1
  _value=${2:-}
  _hex=
  case $_value in
    sha256:*) _hex=${_value#sha256:} ;;
  esac
  if [ -z "$_hex" ] \
    || [ "${#_hex}" -ne 64 ] \
    || [ -n "$(printf '%s' "$_hex" | tr -d '0-9a-f')" ]; then
    echo "malformed digest: $_name is not a sha256 identity ('$_value')" >&2
    return 1
  fi
}

# tool_version NAME
# Reads NAME_VERSION (for example SYFT_VERSION) from ci/common/tools/tool-versions.list and
# prints it. Fails, naming the entry, when the file or the entry is missing,
# or the value is malformed (a release version is digits separated by dots).
tool_version() {
  _name=$1
  _var=${_name}_VERSION
  _file=$CI_REPO_ROOT/ci/common/tools/tool-versions.list
  if [ ! -f "$_file" ] || [ ! -r "$_file" ]; then
    echo "missing tool version file: $_file" >&2
    return 1
  fi
  _v=$(grep -E "^${_var}=" "$_file" | tail -n 1 | cut -d= -f2-)
  if [ -z "$_v" ]; then
    echo "missing tool version: $_var in ci/common/tools/tool-versions.list" >&2
    return 1
  fi
  if ! printf '%s\n' "$_v" | grep -Eq '^[0-9]+(\.[0-9]+)*$'; then
    echo "malformed tool version for $_var in ci/common/tools/tool-versions.list: '$_v'" >&2
    return 1
  fi
  printf '%s\n' "$_v"
}

# ensure_apk_packages PACKAGES
# The pinned Alpine base ships only the C runtime: the release binaries the
# installers fetch need more of the runtime (measured on the first real
# run, 2026-12-02 — the caxa-packaged cdxgen alias and the cyclonedx-cli
# musl binary dynamically link libstdc++.so.6/libgcc_s.so.1 and fail to
# load without them, and cyclonedx-cli is a .NET single-file application
# that FailFasts without ICU). Preinstalls the named packages from the
# base's own package repository — a failed install is a failed installer
# (fail-closed, the binary cannot run without them); where no package
# manager exists the step is a no-op (the hermetic test sandboxes, any
# non-Alpine host carrying the libraries another way).
ensure_apk_packages() {
  _packages=${1:-}
  if command -v apk >/dev/null 2>&1; then
    # shellcheck disable=SC2086
    apk add --no-cache $_packages
  fi
}

# stage_runtime_libs INSTALL_DIR PATTERN...
# Stages the shared libraries the release binaries dynamically link (the
# ones ensure_apk_packages preinstalled) from the base's library paths
# into INSTALL_DIR, beside the binary. The isolated scan invocations (design
# D1 of the harden-pipeline-isolation change) run the binary in a fresh
# container where INSTALL_DIR is the mounted bin directory, so the runtime
# libraries must travel with the binary; the consumer passes
# LD_LIBRARY_PATH=/usr/local/bin. A no-op where no package manager exists
# (the hermetic test sandboxes, any non-Alpine host carrying the libraries
# another way); a failed copy or an unmatched pattern fails closed, naming
# it — the binary cannot run without the libraries. The searched library
# paths are RUNTIME_LIB_DIRS (default "/lib /usr/lib") — the seam the
# hermetic tests use to stage fixture libraries.
stage_runtime_libs() {
  _dest=$1
  shift
  if ! command -v apk >/dev/null 2>&1; then
    return 0
  fi
  _dirs=${RUNTIME_LIB_DIRS:-"/lib /usr/lib"}
  _matched=0
  for _dir in $_dirs; do
    for _pattern in "$@"; do
      for _lib in "$_dir"/$_pattern; do
        [ -e "$_lib" ] || continue
        mkdir -p "$_dest"
        cp -L "$_lib" "$_dest/" || return 1
        _matched=1
      done
    done
  done
  if [ "$_matched" -ne 1 ]; then
    echo "stage_runtime_libs: no runtime library matched: $*" >&2
    return 1
  fi
}

# tool_digest NAME
# Reads NAME_SHA256 (for example CYCLONEDX_CLI_SHA256) from
# ci/common/tools/tool-versions.list and prints the committed digest. This is the
# committed-digest pattern (design D2): the tool publishes no checksums
# sidecar, so the integrity pin is the in-repo digest — verified in-repo,
# never fetched at runtime. Fails, naming the entry, when the file or the
# entry is missing, or the value is not a sha256:<64 hex> identity.
tool_digest() {
  _name=$1
  _var=${_name}_SHA256
  _file=$CI_REPO_ROOT/ci/common/tools/tool-versions.list
  if [ ! -f "$_file" ] || [ ! -r "$_file" ]; then
    echo "missing tool version file: $_file" >&2
    return 1
  fi
  _v=$(grep -E "^${_var}=" "$_file" | tail -n 1 | cut -d= -f2-)
  if [ -z "$_v" ]; then
    echo "missing tool digest: $_var in ci/common/tools/tool-versions.list" >&2
    return 1
  fi
  case $_v in
    sha256:*) ;;
    *)
      echo "malformed tool digest for $_var in ci/common/tools/tool-versions.list: '$_v' (expected sha256:<64 hex>)" >&2
      return 1
      ;;
  esac
  _hex=${_v#sha256:}
  if [ "${#_hex}" -ne 64 ] \
    || [ -n "$(printf '%s' "$_hex" | tr -d '0-9a-f')" ]; then
    echo "malformed tool digest for $_var in ci/common/tools/tool-versions.list: '$_v' (expected sha256:<64 hex>)" >&2
    return 1
  fi
  printf '%s\n' "$_v"
}

# committed_release_asset TOOL ASSET_URL COMMITTED_DIGEST DIR
# The committed-digest release path (design D4 of the degrease change):
# one audit site for the integrity verification the regctl and cyclonedx-cli
# installers carried byte-identically. The release asset comes from the
# project cache when the job restored it (TARBALL_CACHE_DIR/<asset>), or is
# downloaded; either way the bytes are verified against the committed
# digest before anything is installed. On a failed download or a mismatch
# the helper fails closed, naming the tool; the caller installs nothing. A
# fetched asset is stored in the cache only after it verified. Prints the
# verified asset's path.
committed_release_asset() {
  _tool=$1
  _asset_url=$2
  _digest=${3#sha256:}
  _dir=$4
  _asset=$(basename -- "$_asset_url")
  _from=
  if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ -f "$TARBALL_CACHE_DIR/$_asset" ]; then
    _from=$TARBALL_CACHE_DIR/$_asset
  fi
  if [ -z "$_from" ]; then
    if ! wget -q -O "$_dir/$_asset" "$_asset_url"; then
      echo "install-$_tool: downloading $_asset failed" >&2
      return 1
    fi
    _from=$_dir/$_asset
  fi
  _actual=$(sha256sum "$_from" | cut -d' ' -f1)
  if [ "$_actual" != "$_digest" ]; then
    echo "install-$_tool: the checksum of $_asset does not match the committed digest (expected $_digest, got $_actual)" >&2
    return 1
  fi
  if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ "$_from" = "$_dir/$_asset" ]; then
    # Best-effort: a failed cache write costs the next run its hit, not the
    # install.
    mkdir -p "$TARBALL_CACHE_DIR"
    cp -f "$_from" "$TARBALL_CACHE_DIR/$_asset" 2>/dev/null || true
  fi
  printf '%s\n' "$_from"
}

# cached_release_asset TOOL ASSET_URL CHECKSUMS_URL DIR
# The installer release path (design D3): the release's published checksums
# file is fetched fresh on every run — never cached — and the release asset
# is verified against it before use, whether the asset came from the project
# cache (TARBALL_CACHE_DIR/<asset>; the job's cache key is scoped to the tool
# version, so a version bump is a different entry) or was downloaded. On a
# checksum-fetch failure or a mismatch the helper fails closed, naming the
# tool; the caller installs nothing. A fetched tarball is stored in the
# cache only after it verified. Prints the verified asset's path.
cached_release_asset() {
  _tool=$1
  _asset_url=$2
  _checksums_url=$3
  _dir=$4
  _asset=$(basename -- "$_asset_url")
  _checksums=$(basename -- "$_checksums_url")
  _from=
  if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ -f "$TARBALL_CACHE_DIR/$_asset" ]; then
    _from=$TARBALL_CACHE_DIR/$_asset
  fi
  if [ -z "$_from" ]; then
    if ! wget -q -O "$_dir/$_asset" "$_asset_url"; then
      echo "install-$_tool: downloading $_asset failed" >&2
      return 1
    fi
    _from=$_dir/$_asset
  fi
  if ! wget -q -O "$_dir/$_checksums" "$_checksums_url"; then
    echo "install-$_tool: downloading $_checksums failed" >&2
    return 1
  fi
  _asset_dir=$(dirname -- "$_from")
  if ! (cd "$_asset_dir" && grep -E "[[:space:]]${_asset}\$" "$_dir/$_checksums" | sha256sum -c - >/dev/null); then
    echo "install-$_tool: the checksum of $_asset does not match the release checksums file" >&2
    return 1
  fi
  if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ "$_from" = "$_dir/$_asset" ]; then
    # Best-effort: a failed cache write costs the next run its hit, not the
    # install. The directory is created here — a fresh workspace restoring
    # a cache miss has none.
    mkdir -p "$TARBALL_CACHE_DIR"
    cp -f "$_from" "$TARBALL_CACHE_DIR/$_asset" 2>/dev/null || true
  fi
  printf '%s\n' "$_from"
}
