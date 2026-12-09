#!/bin/sh
# Install regctl into this job from its GitHub release (design D1 of the
# regctl change): the static Go binary of the regclient project, verified
# against the **committed** digest in ci/tool-versions.list. regctl publishes
# no checksums sidecar, so the in-repo digest is the integrity pin —
# reviewed as part of the version bump, never fetched at runtime. The
# version and the digest come from ci/tool-versions.list; the download uses
# the busybox wget of the pinned Alpine base. The binary is static: no apk
# packages to preinstall (measured at implementation, the regctl-linux-amd64
# asset is a self-contained Go binary — the cyclonedx installer's
# runtime-library preinstall step has no counterpart here).
# The release asset is cached by TARBALL_CACHE_DIR, version-keyed (the cache
# key is scoped to the tool version file), and the cached bytes are verified
# against the committed digest exactly like a fresh download.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
. ./ci/lib.sh

version=$(tool_version REGCTL) || exit 1
digest=$(tool_digest REGCTL) || exit 1
arch=$(uname -m)
case $arch in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *)
    echo "install-regctl: unsupported architecture '$arch'" >&2
    exit 1
    ;;
esac
install_dir=${INSTALL_DIR:-/usr/local/bin}
base="https://github.com/regclient/regclient/releases/download/v${version}"
asset="regctl-linux-${arch}"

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
    echo "install-regctl: downloading $asset failed" >&2
    exit 1
  fi
  from=$tmp/$asset
fi
actual=$(sha256sum "$from" | cut -d' ' -f1)
if [ "$actual" != "${digest#sha256:}" ]; then
  echo "install-regctl: the checksum of $asset does not match the committed digest (expected ${digest#sha256:}, got $actual)" >&2
  exit 1
fi
if [ -n "${TARBALL_CACHE_DIR:-}" ] && [ "$from" = "$tmp/$asset" ]; then
  # Best-effort: a failed cache write costs the next run its hit, not the
  # install.
  mkdir -p "$TARBALL_CACHE_DIR"
  cp -f "$from" "$TARBALL_CACHE_DIR/$asset" 2>/dev/null || true
fi

mkdir -p "$install_dir"
cp "$from" "$install_dir/regctl"
chmod 0755 "$install_dir/regctl"
echo "install-regctl: regctl ${version} installed in $install_dir"
