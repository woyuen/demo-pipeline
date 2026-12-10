#!/bin/sh
# Install Cosign into this job from its checksum-verified GitHub release
# (design D8, D3): the release ships a bare binary, taken from the project
# cache when the job restored it, or downloaded, and verified against the
# release's published checksums file — fetched fresh on every run, never
# cached — before anything is installed into $INSTALL_DIR. The version comes
# from ci/common/tools/tool-versions.list; the download uses the busybox wget of the
# pinned Alpine base, so no package is installed at runtime.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
. ./ci/common/tools/lib.sh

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

asset_path=$(cached_release_asset cosign "$base/$asset" "$base/cosign_checksums.txt" "$tmp") || exit 1

mkdir -p "$install_dir"
cp "$asset_path" "$install_dir/cosign"
chmod 0755 "$install_dir/cosign"
echo "install-cosign: cosign ${version} installed in $install_dir"
