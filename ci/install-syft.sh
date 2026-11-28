#!/bin/sh
# Install Syft into this job from its checksum-verified GitHub release
# (design D8): the tarball is downloaded together with the release's
# published checksums file, the tarball line is checked with sha256sum
# before anything is extracted, and only then does the binary land in
# $INSTALL_DIR. The version comes from ci/tool-versions.list; the download
# uses the busybox wget of the pinned Alpine base, so no package is
# installed at runtime.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
. ./ci/lib.sh

version=$(tool_version SYFT) || exit 1
arch=$(uname -m)
case $arch in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *)
    echo "install-syft: unsupported architecture '$arch'" >&2
    exit 1
    ;;
esac
install_dir=${INSTALL_DIR:-/usr/local/bin}
base="https://github.com/anchore/syft/releases/download/v${version}"
asset="syft_${version}_linux_${arch}.tar.gz"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

if ! wget -q -O "$tmp/$asset" "$base/$asset"; then
  echo "install-syft: downloading $asset failed" >&2
  exit 1
fi
if ! wget -q -O "$tmp/checksums.txt" "$base/syft_${version}_checksums.txt"; then
  echo "install-syft: downloading syft_${version}_checksums.txt failed" >&2
  exit 1
fi
if ! (cd "$tmp" && grep -E "[[:space:]]${asset}\$" checksums.txt | sha256sum -c -); then
  echo "install-syft: the checksum of $asset does not match the release checksums file" >&2
  exit 1
fi

mkdir -p "$install_dir"
tar -C "$install_dir" -xzf "$tmp/$asset" syft
echo "install-syft: syft ${version} installed in $install_dir"
