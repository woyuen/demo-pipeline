#!/bin/sh
# Install Grype into this job from its committed-digest-verified GitHub
# release (design D8; the close-audit-findings change): the release asset
# comes from the project cache when the job restored it, or is downloaded,
# and is verified in-repo against the committed sha256 digest of the asset
# in ci/common/tools/tool-versions.list — a release's published checksums
# travel over the same channel as the asset and prove nothing about a
# compromised origin, so nothing is fetched to verify against. The version
# and the digest come from ci/common/tools/tool-versions.list; the download
# uses the busybox wget of the pinned Alpine base, so no package is
# installed at runtime.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
. ./ci/common/tools/lib.sh

version=$(tool_version GRYPE) || exit 1
digest=$(tool_digest GRYPE) || exit 1
arch=$(uname -m)
case $arch in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *)
    echo "install-grype: unsupported architecture '$arch'" >&2
    exit 1
    ;;
esac
install_dir=${INSTALL_DIR:-/usr/local/bin}
base="https://github.com/anchore/grype/releases/download/v${version}"
asset="grype_${version}_linux_${arch}.tar.gz"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

asset_path=$(committed_release_asset grype "$base/$asset" "$digest" "$tmp") || exit 1

mkdir -p "$install_dir"
tar -C "$install_dir" -xzf "$asset_path" grype
echo "install-grype: grype ${version} installed in $install_dir"
