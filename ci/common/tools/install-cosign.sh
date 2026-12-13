#!/bin/sh
# Install Cosign into this job from its committed-digest-verified GitHub
# release (design D8; the close-audit-findings change): the release ships a
# bare binary, taken from the project cache when the job restored it, or
# downloaded, and verified in-repo against the committed sha256 digest of
# the asset in ci/common/tools/tool-versions.list — a release's published
# checksums travel over the same channel as the asset and prove nothing
# about a compromised origin, so nothing is fetched to verify against.
# The version and the digest come from ci/common/tools/tool-versions.list; the
# download uses the busybox wget of the pinned Alpine base, so no package
# is installed at runtime.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
. ./ci/common/tools/lib.sh

version=$(tool_version COSIGN) || exit 1
digest=$(tool_digest COSIGN) || exit 1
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

asset_path=$(committed_release_asset cosign "$base/$asset" "$digest" "$tmp") || exit 1

mkdir -p "$install_dir"
cp "$asset_path" "$install_dir/cosign"
chmod 0755 "$install_dir/cosign"
echo "install-cosign: cosign ${version} installed in $install_dir"
