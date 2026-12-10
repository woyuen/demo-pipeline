#!/bin/sh
# Install Syft into this job from its checksum-verified GitHub release
# (design D8, D3): the release asset comes from the project cache when the
# job restored it, or is downloaded, and is verified against the release's
# published checksums file — fetched fresh on every run, never cached —
# before anything is extracted into $INSTALL_DIR. The version comes from
# ci/common/tools/tool-versions.list; the download uses the busybox wget of the pinned
# Alpine base, so no package is installed at runtime.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
. ./ci/common/tools/lib.sh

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

asset_path=$(cached_release_asset syft "$base/$asset" "$base/syft_${version}_checksums.txt" "$tmp") || exit 1

mkdir -p "$install_dir"
tar -C "$install_dir" -xzf "$asset_path" syft
echo "install-syft: syft ${version} installed in $install_dir"
