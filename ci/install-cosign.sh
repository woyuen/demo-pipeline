#!/bin/sh
# Install Cosign into this job from its checksum-verified GitHub release
# (design D8): the release ships a bare binary, downloaded together with the
# release's published checksums file; the binary's line is checked with
# sha256sum before anything is installed into $INSTALL_DIR. The version comes
# from ci/tool-versions.list; the download uses the busybox wget of the
# pinned Alpine base, so no package is installed at runtime.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
. ./ci/lib.sh

version=$(tool_version COSIGN) || exit 1
arch=$(uname -m)
case $arch in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *)
    echo "install-cosign: unsupported architecture '$arch'" >&2
    exit 1
    ;;
esac
install_dir=${INSTALL_DIR:-/usr/local/bin}
base="https://github.com/sigstore/cosign/releases/download/v${version}"
asset="cosign-linux-${arch}"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if ! wget -q -O "$tmp/$asset" "$base/$asset"; then
  echo "install-cosign: downloading $asset failed" >&2
  exit 1
fi
if ! wget -q -O "$tmp/checksums.txt" "$base/cosign_checksums.txt"; then
  echo "install-cosign: downloading cosign_checksums.txt failed" >&2
  exit 1
fi
if ! (cd "$tmp" && grep -E "[[:space:]]${asset}\$" checksums.txt | sha256sum -c -); then
  echo "install-cosign: the checksum of $asset does not match the release checksums file" >&2
  exit 1
fi

mkdir -p "$install_dir"
cp "$tmp/$asset" "$install_dir/cosign"
chmod 0755 "$install_dir/cosign"
echo "install-cosign: cosign ${version} installed in $install_dir"
