#!/bin/sh
# Install cyclonedx-cli into this job from its GitHub release (design D2):
# the standalone self-contained (musl) binary, verified against the
# **committed** digest in ci/common/tools/tool-versions.list. cyclonedx-cli publishes no
# checksums sidecar, so the in-repo digest is the integrity pin — reviewed
# as part of the version bump, never fetched at runtime. The version and
# the digest come from ci/common/tools/tool-versions.list; the download uses the busybox
# wget of the pinned Alpine base. Measured on the first real run
# (2026-12-02): the musl binary still dynamically links the C++ runtime
# shared libraries the pinned Alpine base does not ship, and the tool is a
# .NET single-file application that FailFasts without ICU — so the
# installer preinstalls both from the base's own package repository before
# anything is installed (ensure_apk_packages in ci/common/tools/lib.sh, shared with
# install-cbom.sh; the digest verification of the download stays
# fail-closed).
# The release asset is cached by TARBALL_CACHE_DIR, version-keyed (the
# cache key is scoped to the tool version file), and the cached bytes are
# verified against the committed digest exactly like a fresh download.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
. ./ci/common/tools/lib.sh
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
# or is downloaded; either way the shared helper verifies it against the
# committed digest before anything is installed (one audit site, design D4
# of the degrease change).
from=$(committed_release_asset cyclonedx-cli "$base/$asset" "$digest" "$tmp") || exit 1

# The C++ runtime and ICU libraries the .NET binary dynamically link are
# staged beside it — before the binary installs, so a failed staging
# installs nothing: the isolated validation invocation (design D1 of
# harden-pipeline-isolation) runs the binary in a fresh container whose
# /usr/local/bin is the mounted bin directory, reached over
# LD_LIBRARY_PATH.
stage_runtime_libs "$install_dir" 'libstdc++.so*' 'libgcc_s.so*' 'libicu*.so*' || exit 1
# The ICU data file is what the .NET runtime's ICU actually initializes
# from: the pinned Alpine base's icu-libs ships only the data shim
# (libicudata.so, ~9 KB), the data itself is the icu-data-en package's
# icudt*.dat under /usr/share/icu/<version>/. A fresh scan container ships
# no /usr/share/icu, so the data file is staged flat beside the binary and
# the consumer passes ICU_DATA=/usr/local/bin (measured 2026-12-10: the
# staged libraries alone abort with "Could not load ICU data. UErrorCode:
# 2"; the staged libraries plus the staged data file pass). The search
# path is ICU_DATA_SRC (default /usr/share/icu); a search that matches
# nothing fails closed — the failure is loud in the provision step, not a
# mystery abort in the isolated scan.
mkdir -p "$install_dir"
_icu_staged=
for _icu_dir in ${ICU_DATA_SRC:-/usr/share/icu}/*/; do
  for _icu_data in "$_icu_dir"icudt*.dat; do
    [ -e "$_icu_data" ] || continue
    cp "$_icu_data" "$install_dir/" || exit 1
    _icu_staged=1
  done
done
if [ -z "$_icu_staged" ]; then
  echo "install-cyclonedx-cli: no ICU data file under '${ICU_DATA_SRC:-/usr/share/icu}' (icudt*.dat) — the .NET runtime cannot initialize without it" >&2
  exit 1
fi
mkdir -p "$install_dir"
cp "$from" "$install_dir/cyclonedx"
chmod 0755 "$install_dir/cyclonedx"
echo "install-cyclonedx-cli: cyclonedx ${version} installed in $install_dir"
