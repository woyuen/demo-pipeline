#!/bin/sh
# Install cdxgen's CBOM alias into this job from its committed-digest-
# verified GitHub release (design D2; the close-audit-findings change):
# the release asset is a standalone (musl) binary verified in-repo against
# the committed sha256 digest of the asset in
# ci/common/tools/tool-versions.list — a release's published `.sha256` sidecar
# travels over the same channel as the asset and proves nothing about a
# compromised origin, so nothing is fetched to verify against. The version
# and the digest come from ci/common/tools/tool-versions.list; the
# download uses the busybox wget of the pinned Alpine base. Measured on
# the first real run (2026-12-02): the binary is caxa-packaged — it embeds
# a Node runtime that dynamically links the C++ runtime shared libraries
# the pinned Alpine base does not ship — so the installer preinstalls them
# from the base's own package repository before anything is installed
# (ensure_apk_packages in ci/common/tools/lib.sh, shared with
# install-cyclonedx-cli.sh; no-op where no package manager exists, and the
# digest verification of the download stays fail-closed).
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
. ./ci/common/tools/lib.sh
ensure_apk_packages "libstdc++ libgcc"

version=$(tool_version CDXGEN_CBOM) || exit 1
digest=$(tool_digest CDXGEN_CBOM) || exit 1
arch=$(uname -m)
case $arch in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *)
    echo "install-cbom: unsupported architecture '$arch'" >&2
    exit 1
    ;;
esac
install_dir=${INSTALL_DIR:-/usr/local/bin}
base="https://github.com/CycloneDX/cdxgen/releases/download/v${version}"
asset="cbom-linux-${arch}-musl"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

asset_path=$(committed_release_asset cbom "$base/$asset" "$digest" "$tmp") || exit 1

# The C++ runtime libraries the binary dynamically link are staged beside
# it — before the binary installs, so a failed staging installs nothing:
# the isolated scan invocations (design D1 of harden-pipeline-isolation)
# run the binary in a fresh container whose /usr/local/bin is the mounted
# bin directory, reached over LD_LIBRARY_PATH.
stage_runtime_libs "$install_dir" 'libstdc++.so*' 'libgcc_s.so*' || exit 1
mkdir -p "$install_dir"
cp "$asset_path" "$install_dir/cbom"
chmod 0755 "$install_dir/cbom"
echo "install-cbom: cbom ${version} installed in $install_dir"
