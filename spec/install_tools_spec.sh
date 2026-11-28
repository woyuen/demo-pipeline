#!/bin/sh
# Hermetic specs for the per-tool installers (ci/install-*.sh): each installs
# its tool from the release recorded in ci/tool-versions.list, verifying the
# downloaded artifact against the release's published checksums file before
# anything is installed. wget is stubbed on PATH and serves files from a
# fixture release directory — no network — and the fixture's checksums are
# computed from the fixture artifacts, so a mismatch is provable by
# tampering with the fixture.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

# The tool versions under test come from the committed versions file.
SYFT_V=$(grep '^SYFT_VERSION=' "$REPO_ROOT/ci/tool-versions.list" | cut -d= -f2-)
GRYPE_V=$(grep '^GRYPE_VERSION=' "$REPO_ROOT/ci/tool-versions.list" | cut -d= -f2-)
COSIGN_V=$(grep '^COSIGN_VERSION=' "$REPO_ROOT/ci/tool-versions.list" | cut -d= -f2-)

# new_root DIR: the fixture. ci/ carries lib.sh, the three installers and a
# copy of the versions file (examples may tamper with it); bin/ carries a
# stub wget serving $WGET_FIXTURE by URL basename.
new_root() {
  mkdir -p "$1/ci" "$1/bin" "$1/release"
  cp "$REPO_ROOT"/ci/lib.sh "$REPO_ROOT"/ci/install-syft.sh \
    "$REPO_ROOT"/ci/install-grype.sh "$REPO_ROOT"/ci/install-cosign.sh "$1/ci/"
  cp "$REPO_ROOT"/ci/tool-versions.list "$1/ci/"
  cat >"$1/bin/wget" <<'STUB'
#!/bin/sh
# Stub download: serves the file whose basename matches the URL from
# $WGET_FIXTURE; a missing file or WGET_RC != 0 simulates a failed download.
out=
url=
prev=
for a in "$@"; do
  case $prev in
    -O) out=$a ;;
  esac
  case $a in
    http*) url=$a ;;
  esac
  prev=$a
done
[ "${WGET_RC:-0}" -ne 0 ] && exit "$WGET_RC"
if [ -n "${WGET_OMIT:-}" ] && [ "$(basename "$url")" = "$WGET_OMIT" ]; then
  exit 1
fi
src="$WGET_FIXTURE/$(basename "$url")"
if [ ! -f "$src" ]; then
  echo "wget stub: no fixture for $url" >&2
  exit 1
fi
cp "$src" "$out"
STUB
  chmod +x "$1/bin/wget"
}

# add_release_artifact NAME FILE: builds the checksums line for FILE as the
# release would publish it.
add_release_artifact() {
  sum=$(sha256sum "$2" | cut -d' ' -f1)
  printf '%s  %s\n' "$sum" "$(basename "$2")" >>"$1"
}

# run_install TOOL [WGET_RC]: runs one installer from inside the fixture, as
# the CI job runs it from the repository root.
run_install() {
  (
    cd "$ROOT" && PATH="$ROOT/bin:/usr/bin:/bin" \
      WGET_FIXTURE="$RELEASE" WGET_RC="${2:-0}" \
      INSTALL_DIR="$ROOT/usr-local" \
      exec sh "./ci/install-$1.sh"
  ) >"$ROOT/job.out" 2>&1
}

Describe 'ci/install-*.sh'
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"; RELEASE="$ROOT/release"
    rm -rf "$ROOT"
    new_root "$ROOT"
    printf "#!/bin/sh\n" >"$RELEASE/fake-tool"
    cp "$RELEASE/fake-tool" "$RELEASE/syft"
    tar -C "$RELEASE" -czf "$RELEASE/syft_${SYFT_V}_linux_amd64.tar.gz" syft
    add_release_artifact "$RELEASE/syft_${SYFT_V}_checksums.txt" "$RELEASE/syft_${SYFT_V}_linux_amd64.tar.gz"
    cp "$RELEASE/fake-tool" "$RELEASE/grype"
    tar -C "$RELEASE" -czf "$RELEASE/grype_${GRYPE_V}_linux_amd64.tar.gz" grype
    add_release_artifact "$RELEASE/grype_${GRYPE_V}_checksums.txt" "$RELEASE/grype_${GRYPE_V}_linux_amd64.tar.gz"
    cp "$RELEASE/fake-tool" "$RELEASE/cosign-linux-amd64"
    add_release_artifact "$RELEASE/cosign_checksums.txt" "$RELEASE/cosign-linux-amd64"'

  It 'installs syft from the checksum-verified release'
    When call run_install syft
    The status should be success
    The path "$ROOT/usr-local/syft" should be exist
    The contents of file "$ROOT/job.out" should include "syft ${SYFT_V} installed"
  End

  It 'installs grype from the checksum-verified release'
    When call run_install grype
    The status should be success
    The path "$ROOT/usr-local/grype" should be exist
    The contents of file "$ROOT/job.out" should include "grype ${GRYPE_V} installed"
  End

  It 'installs cosign as an executable from the checksum-verified release'
    When call run_install cosign
    The status should be success
    The path "$ROOT/usr-local/cosign" should be exist
    The path "$ROOT/usr-local/cosign" should be executable
    The contents of file "$ROOT/job.out" should include "cosign ${COSIGN_V} installed"
  End

  It 'fails closed on a checksum mismatch and installs nothing'
    printf '0%.0s' $(seq 1 64) >"$ROOT/zeroes"
    sum=$(cat "$ROOT/zeroes")
    printf '%s  %s\n' "$sum" "syft_${SYFT_V}_linux_amd64.tar.gz" \
      >"$RELEASE/syft_${SYFT_V}_checksums.txt"
    When call run_install syft
    The status should be failure
    The contents of file "$ROOT/job.out" should include "does not match the release checksums file"
    The path "$ROOT/usr-local/syft" should not be exist
  End

  It 'fails closed when the version entry is missing'
    grep -v '^SYFT_VERSION=' "$ROOT/ci/tool-versions.list" >"$ROOT/ci/tool-versions.list.filtered"
    mv "$ROOT/ci/tool-versions.list.filtered" "$ROOT/ci/tool-versions.list"
    When call run_install syft
    The status should be failure
    The contents of file "$ROOT/job.out" should include "missing tool version: SYFT_VERSION"
    The path "$ROOT/usr-local/syft" should not be exist
  End

  It 'fails closed when the version entry is malformed'
    printf 'SYFT_VERSION=v1.57.2\n' >>"$ROOT/ci/tool-versions.list"
    When call run_install syft
    The status should be failure
    The contents of file "$ROOT/job.out" should include "malformed tool version for SYFT_VERSION"
    The path "$ROOT/usr-local/syft" should not be exist
  End

  It 'fails closed when the artifact download fails'
    When call run_install syft 1
    The status should be failure
    The contents of file "$ROOT/job.out" should include "downloading syft_${SYFT_V}_linux_amd64.tar.gz failed"
    The path "$ROOT/usr-local/syft" should not be exist
  End

  It 'fails closed when the checksums file cannot be downloaded'
    export WGET_OMIT="syft_${SYFT_V}_checksums.txt"
    When call run_install syft
    The status should be failure
    The contents of file "$ROOT/job.out" should include "downloading syft_${SYFT_V}_checksums.txt failed"
    The path "$ROOT/usr-local/syft" should not be exist
  End
End
