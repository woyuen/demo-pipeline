#!/bin/sh
# Install cyclonedx-cli into this job from its GitHub release (design D2):
# the standalone self-contained (musl) binary, verified against the
# **committed** digest in ci/tool-versions.list. cyclonedx-cli publishes no
# checksums sidecar, so the in-repo digest is the integrity pin — reviewed
# as part of the version bump, never fetched at runtime. The version and
# the digest come from ci/tool-versions.list; the download uses the busybox
# wget of the pinned Alpine base. Measured on the first real run
# (2026-12-02): the musl binary still dynamically links the C++ runtime
# shared libraries the pinned Alpine base does not ship, and the tool is a
# .NET single-file application that FailFasts without ICU — so the
# installer preinstalls both from the base's own package repository before
# anything is installed (ensure_apk_packages in ci/lib.sh, shared with
# install-cbom.sh; the digest verification of the download stays
# fail-closed).
# The release asset is cached by TARBALL_CACHE_DIR, version-keyed (the
# cache key is scoped to the tool version file), and the cached bytes are
# verified against the committed digest exactly like a fresh download.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
. ./ci/lib.sh
ensure_apk_packages "libstdc++ libgcc"
ensure_apk_packages "icu-libs"

version=$(tool_version CYCLONEDX_CLI) || exit 1
digest=$(tool_digest CYCLONEDX_CLI) || exit 1
arch=$(uname -m)
case $arch in
  x86_64) arch=x64 ;;
  aarch64) arch=arm64 ;;
  *)
    echo "install-cyclonedx-cli: unsupported architecture '$arch'" >&2
    exit 1
    ;;
esac
install_dir=${INSTALL_DIR:-/usr/local/bin}
base="https://github.com/CycloneDX/cyclonedx-cli/releases/download/v${version}"
asset="cyclonedx-linux-musl-${arch}"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# The release asset comes from the project cache when the job restored it,
# or is downloaded; either way it is verified against the committed digest
# before anything is installed.
from=
if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ -f "$TARBALL_CACHE_DIR/$asset" ]; then
  from=$TARBALL_CACHE_DIR/$asset
else
  if ! wget -q -O "$tmp/$asset" "$base/$asset"; then
    echo "install-cyclonedx-cli: downloading $asset failed" >&2
    exit 1
  fi
  from=$tmp/$asset
fi
actual=$(sha256sum "$from" | cut -d' ' -f1)
if [ "$actual" != "${digest#sha256:}" ]; then
  echo "install-cyclonedx-cli: the checksum of $asset does not match the committed digest (expected ${digest#sha256:}, got $actual)" >&2
  exit 1
fi
if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ "$from" = "$tmp/$asset" ]; then
  # Best-effort: a failed cache write costs the next run its hit, not the
  # install.
  mkdir -p "$TARBALL_CACHE_DIR"
  cp -f "$from" "$TARBALL_CACHE_DIR/$asset" 2>/dev/null || true
fi

mkdir -p "$install_dir"
cp "$from" "$install_dir/cyclonedx"
chmod 0755 "$install_dir/cyclonedx"
echo "install-cyclonedx-cli: cyclonedx ${version} installed in $install_dir"
