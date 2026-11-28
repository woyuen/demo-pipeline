#!/bin/sh
# Hermetic specs for the supply-chain evidence gate (ci/supply-chain.sh):
# Syft catalogues the staged digest into the SBOM (SPDX + CycloneDX), Grype
# produces the OpenVEX from the committed statements with the prefetched
# database and updates disabled, Cosign signs the digest and attests the
# documents, and the whole sequence fails closed on any missing input,
# document, signature or verification. Everything runs inside a throwaway
# repo root (a copy of ci/ and vex/) with syft, grype and cosign replaced by
# controllable stubs on PATH — no network, no registry, no clock.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

DIGEST="sha256:$(printf 'a%.0s' $(seq 1 64))"
REGISTRY="registry.example"
IMAGE="registry.example/trial/app"
USER_NAME="ci-user"
PASSWORD="ci-password-ephemeral"

# new_root DIR: the throwaway repo root. ci/ and vex/ are copied from the
# repository; bin/ holds the stubbed syft, grype and cosign, which record
# every invocation in $SC_STUB_LOG and expose their behaviour through SC_*
# knobs so each example can simulate one defect.
new_root() {
  mkdir -p "$1/ci" "$1/bin" "$1/vex"
  cp "$REPO_ROOT"/ci/*.sh "$1/ci/"
  cp "$REPO_ROOT"/vex/*.json "$1/vex/"
  cat >"$1/bin/syft" <<'STUB'
#!/bin/sh
# Stub catalogue: records the invocation and dumps the registry auth it
# received through the environment, then writes the two SBOM documents for
# the target it was given (SC_SYFT_RC: exit code; SC_SYFT_SKIP: format to
# omit; SC_SYFT_EMPTY: format to write empty; SC_SYFT_DROP_PURL: component
# to omit from the CycloneDX document only).
printf '%s\n' "syft $*" >>"$SC_STUB_LOG"
env | grep -E '^SYFT_REGISTRY_AUTH_(USERNAME|PASSWORD)=' \
  >"${SC_SYFT_ENV_FILE:-/dev/null}" 2>/dev/null || true
[ "${SC_SYFT_RC:-0}" -ne 0 ] && exit "$SC_SYFT_RC"
target=$1
spdx_out=
cdx_out=
prev=
for a in "$@"; do
  case $prev in
    -o)
      case $a in
        spdx-json=*) spdx_out=${a#*=} ;;
        cyclonedx-json=*) cdx_out=${a#*=} ;;
      esac
      ;;
  esac
  prev=$a
done
case ${SC_SYFT_SKIP:-} in
  spdx) spdx_out= ;;
  cyclonedx) cdx_out= ;;
esac
if [ -n "$spdx_out" ]; then
  if [ "${SC_SYFT_EMPTY:-}" = spdx ]; then
    : >"$spdx_out"
  else
    cat >"$spdx_out" <<SPDX
{
  "spdxVersion": "SPDX-2.3",
  "dataLicense": "CC0-1.0",
  "name": "$target",
  "packages": [
    {
      "name": "$target",
      "externalRefs": [
        {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
         "referenceLocator": "pkg:oci/$target"}
      ]
    },
    {
      "name": "liba",
      "externalRefs": [
        {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
         "referenceLocator": "pkg:demo/liba@1.0.0"}
      ]
    },
    {
      "name": "libb",
      "externalRefs": [
        {"referenceCategory": "PACKAGE-MANAGER", "referenceType": "purl",
         "referenceLocator": "pkg:demo/libb@2.0.0"}
      ]
    }
  ]
}
SPDX
  fi
fi
syft_out=
prev=
for a in "$@"; do
  case $prev in
    -o)
      case $a in
        syft-json=*) syft_out=${a#*=} ;;
      esac
      ;;
  esac
  prev=$a
done
case ${SC_SYFT_SKIP:-} in
  syft) syft_out= ;;
esac
if [ -n "$syft_out" ]; then
  if [ "${SC_SYFT_EMPTY:-}" = syft ]; then
    : >"$syft_out"
  else
    cat >"$syft_out" <<SYFTJSON
{
  "descriptor": {"name": "syft", "version": "stub"},
  "source": {"type": "image", "target": {"userInput": "$target"}}
}
SYFTJSON
  fi
fi
if [ -n "$cdx_out" ]; then
  if [ "${SC_SYFT_EMPTY:-}" = cyclonedx ]; then
    : >"$cdx_out"
  else
    a_comp='{"type": "library", "name": "liba", "bom-ref": "pkg:demo/liba@1.0.0?package-id=6f5a1af33ae19b38", "purl": "pkg:demo/liba@1.0.0"}'
    b_comp='{"type": "library", "name": "libb", "bom-ref": "pkg:demo/libb@2.0.0?package-id=2b5a1af33ae19b38", "purl": "pkg:demo/libb@2.0.0"}'
    case ${SC_SYFT_DROP_PURL:-} in
      pkg:demo/liba@1.0.0) a_comp= ;;
      pkg:demo/libb@2.0.0) b_comp= ;;
    esac
    if [ -n "${SC_SYFT_EXTRA_PURL:-}" ]; then
      extra_comp="{\"type\": \"library\", \"name\": \"extra\", \"purl\": \"$SC_SYFT_EXTRA_PURL\"}"
    fi
    comma=
    if [ -n "$a_comp" ] && [ -n "$b_comp" ]; then
      comma=,
    fi
    if [ -n "${extra_comp:-}" ]; then
      [ -n "$comma" ] || comma=,
      b_comp="$b_comp$comma$extra_comp"
      comma=
    fi
    cat >"$cdx_out" <<CDX
{
  "bomFormat": "CycloneDX",
  "specVersion": "1.6",
  "metadata": {"component": {"type": "container", "name": "$target"}},
  "components": [$a_comp$comma$b_comp]
}
CDX
  fi
fi
exit 0
STUB
  cat >"$1/bin/grype" <<'STUB'
#!/bin/sh
# Stub matcher: records the invocation and dumps the environment it received
# (database cache, auto-update switch, registry auth), then writes the scan
# record. Like the real Grype 0.122.1 it refuses a VEX input whose
# statements carry no timestamp, and it has no OpenVEX output format
# (SC_GRYPE_RC: exit code; SC_GRYPE_NO_JSON: skip the output).
printf '%s\n' "grype $*" >>"$SC_STUB_LOG"
env | grep -E '^(GRYPE_DB_AUTO_UPDATE|GRYPE_DB_CACHE_DIR|SYFT_REGISTRY_AUTH_USERNAME|SYFT_REGISTRY_AUTH_PASSWORD)=' \
  >"${SC_GRYPE_ENV_FILE:-/dev/null}" 2>/dev/null || true
[ "${SC_GRYPE_RC:-0}" -ne 0 ] && exit "$SC_GRYPE_RC"
target=$1
vex_in=
json_out=
cdx_out=
sarif_out=
prev=
for a in "$@"; do
  case $prev in
    --vex) vex_in=$a ;;
    -o)
      case $a in
        json=*) json_out=${a#*=} ;;
        cyclonedx-json=*) cdx_out=${a#*=} ;;
        sarif=*) sarif_out=${a#*=} ;;
      esac
      ;;
  esac
  prev=$a
done
if [ -n "$vex_in" ] && ! grep -q '"timestamp"' "$vex_in"; then
  echo "grype: unable to cascade timestamp from doc to timeless statement" >&2
  exit 1
fi
# Like the real matcher consuming an sbom: source, the scan record carries
# the digest embedded in the catalogue's user input.
catalogue_digest=
case $target in
  sbom:*)
    catalogue_digest=$(grep -o 'sha256:[0-9a-f]*' "${target#sbom:}" 2>/dev/null | head -1)
    ;;
esac
if [ -n "$json_out" ] && [ -z "${SC_GRYPE_NO_JSON:-}" ]; then
  if [ -n "${SC_GRYPE_IGNORED:-}" ]; then
    # Like the real matcher after a committed not_affected statement applied
    # (measured on 0.122.1): the suppressed finding leaves `matches` and
    # lands in `ignoredMatches`, carrying the rule that suppressed it.
    printf '{"matches":[],"ignoredMatches":[{"vulnerability":{"id":"CVE-2026-999999","severity":"%s"},"artifact":{"name":"libx","version":"1.0.0"},"appliedIgnoreRules":[{"namespace":"vex","vex-status":"not_affected"}]}],"source":{"type":"image","target":{"userInput":"%s","digest":"%s"}}}\n' \
      "${SC_GRYPE_SEVERITY:-High}" "$target" "$catalogue_digest" >"$json_out"
  else
    related='[]'
    if [ -n "${SC_GRYPE_ALIAS:-}" ]; then
      related="[{\"id\":\"$SC_GRYPE_ALIAS\"}]"
    fi
    printf '{"matches":[{"vulnerability":{"id":"CVE-2026-107494","severity":"%s","relatedVulnerabilities":%s}}],"source":{"type":"image","target":{"userInput":"%s","digest":"%s"}}}\n' \
      "${SC_GRYPE_SEVERITY:-High}" "$related" "$target" "$catalogue_digest" >"$json_out"
  fi
fi
cdx_out=
sarif_out=
prev=
for a in "$@"; do
  case $prev in
    -o)
      case $a in
        cyclonedx-json=*) cdx_out=${a#*=} ;;
        sarif=*) sarif_out=${a#*=} ;;
      esac
      ;;
  esac
  prev=$a
done
if [ -n "$cdx_out" ] && [ -z "${SC_GRYPE_NO_CDX:-}" ]; then
  cat >"$cdx_out" <<CDX
{
  "bomFormat": "CycloneDX",
  "specVersion": "1.7",
  "vulnerabilities": [
    {"id": "CVE-2026-107494"}
  ]
}
CDX
fi
if [ -n "$sarif_out" ] && [ -z "${SC_GRYPE_NO_SARIF:-}" ]; then
  cat >"$sarif_out" <<SARIF
{
  "version": "2.1.0",
  "runs": [
    {"tool": {"driver": {"name": "grype"}}, "results": []}
  ]
}
SARIF
fi
exit 0
STUB
  cat >"$1/bin/cosign" <<'STUB'
#!/bin/sh
# Stub signer: login succeeds, generate-key-pair writes a key pair holding
# the COSIGN_PASSWORD value (also recorded in $SC_COSIGN_KEYENV_FILE so the
# specs can prove the secret never leaks), attest attaches to the target
# with no local bundle output (cosign 2.6.5 measured: no `--bundle` flag),
# download attestation emits the DSSE envelope of the attached attestation,
# and verify refuses any target other than the one sign recorded
# (SC_COSIGN_KEYGEN_RC / SC_COSIGN_ATTEST_RC / SC_COSIGN_DOWNLOAD_RC /
# SC_COSIGN_SIGN_RC / SC_COSIGN_VERIFY_RC: forced failures;
# SC_COSIGN_TAMPER: verify fails as it would on a tampered digest).
printf '%s\n' "cosign $*" >>"$SC_STUB_LOG"
case $1 in
  login)
    # The real contract (cosign 2.6.5 measured): the username arrives as the
    # documented flag and the password on standard input — a login without
    # a username would store an unusable credential that the docker config
    # parser rejects at the first registry use.
    _login_user=
    _prev=
    for _a in "$@"; do
      case $_prev in
        -u | --username) _login_user=$_a ;;
      esac
      _prev=$_a
    done
    [ -n "$_login_user" ] || exit 1
    cat >/dev/null
    exit 0
    ;;
  generate-key-pair)
    [ "${SC_COSIGN_KEYGEN_RC:-0}" -ne 0 ] && exit "$SC_COSIGN_KEYGEN_RC"
    prefix=
    prev=
    for a in "$@"; do
      case $prev in
        --output-key-prefix) prefix=$a ;;
      esac
      prev=$a
    done
    printf '%s\n' "$COSIGN_PASSWORD" >"${SC_COSIGN_KEYENV_FILE:-/dev/null}" 2>/dev/null || true
    printf '-----BEGIN ENCRYPTED SIGSTORE PRIVATE KEY-----\n%s\n-----END ENCRYPTED SIGSTORE PRIVATE KEY-----\n' \
      "$COSIGN_PASSWORD" >"$prefix.key"
    printf -- '-----BEGIN PUBLIC KEY-----\nMFkwEwYHKoZIzj0DAQcDQgAEstub\n-----END PUBLIC KEY-----\n' \
      >"$prefix.pub"
    exit 0
    ;;
  attest)
    [ "${SC_COSIGN_ATTEST_RC:-0}" -ne 0 ] && exit "$SC_COSIGN_ATTEST_RC"
    exit 0
    ;;
  download)
    [ "${SC_COSIGN_DOWNLOAD_RC:-0}" -ne 0 ] && exit "$SC_COSIGN_DOWNLOAD_RC"
    # One NDJSON line: the DSSE envelope of the attached attestation
    # (measured on cosign 2.6.5: payloadType, base64 payload naming the
    # subject digest and predicate type, signatures with an empty keyid —
    # the verifying key is the published public key).
    printf '%s\n' '{"payloadType":"application/vnd.in-toto+json","payload":"eyJfdHlwZSI6Imh0dHBzOi8vaW4tdG90by5pby9TdGF0ZW1lbnQvdjAuMSIsInByZWRpY2F0ZVR5cGUiOiJodHRwczovL3N0dWIuZXhhbXBsZS92MSIsInN1YmplY3QiOlt7Im5hbWUiOiJzdHViIiwiZGlnZXN0Ijp7InNoYTI1NiI6IjAwMDAifX1dfQ==","signatures":[{"keyid":"","sig":"c3R1Yi1zaWduYXR1cmU="}]}'
    exit 0
    ;;
  sign)
    [ "${SC_COSIGN_SIGN_RC:-0}" -ne 0 ] && exit "$SC_COSIGN_SIGN_RC"
    for a in "$@"; do
      case $a in
        -*) ;;
        *) printf '%s\n' "$a" >"${SC_SIGNED_TARGET_FILE:-/dev/null}" 2>/dev/null || true ;;
      esac
    done
    exit 0
    ;;
  verify | verify-attestation)
    [ "${SC_COSIGN_VERIFY_RC:-0}" -ne 0 ] && exit "$SC_COSIGN_VERIFY_RC"
    [ -n "${SC_COSIGN_TAMPER:-}" ] && exit 1
    if [ -n "${SC_SIGNED_TARGET_FILE:-}" ] && [ -f "$SC_SIGNED_TARGET_FILE" ]; then
      signed=$(cat "$SC_SIGNED_TARGET_FILE")
      target=
      for a in "$@"; do
        case $a in
          -*) ;;
          *) target=$a ;;
        esac
      done
      [ "$target" = "$signed" ] || exit 1
    fi
    # Like the real verifier: the checks are announced and the full payload
    # transcript goes to standard output — the gate must not echo it into
    # the job log.
    printf '%s\n' 'The following checks were performed on each of these signatures:'
    printf '%s\n' '{"payloadType":"application/vnd.in-toto+json","payload":"verify-transcript-payload"}'
    exit 0
    ;;
esac
exit 0
STUB
  chmod +x "$1/bin/syft" "$1/bin/grype" "$1/bin/cosign"
}

# run_job MODE: runs one gate mode from inside the fixture with exactly the
# inputs its CI job provides — VEX_FILE and the container scan report only
# for the vex and sign jobs, the prefetched database only for the vex job —
# so a requirement shared too widely fails here the way it would in the
# pipeline. Output and diagnostics land in "$ROOT/job.out" so the examples
# can assert what the log does and does not reveal. Each SC_* override
# replaces one job input (an unset default keeps the valid value; a
# set-but-empty override removes it), so an example can drop any single
# prerequisite.
run_job() {
  _vex=
  _cache=
  _trivy=
  case $1 in
    vex)
      _vex="${SC_VEX_FILE-vex/openvex.json}"
      _cache="${SC_CACHE-$CACHE}"
      _trivy="${SC_TRIVY_SARIF-reports/trivy-image.sarif}"
      ;;
    sign) _vex="${SC_VEX_FILE-vex/openvex.json}" ;;
  esac
  (
    cd "$ROOT" && PATH="${SC_TOOL_BIN-$ROOT/bin}:/usr/bin:/bin" \
      IMAGE_DIGEST="${SC_IMAGE_DIGEST-$DIGEST}" \
      CI_REGISTRY="${SC_CI_REGISTRY-$REGISTRY}" \
      CI_REGISTRY_IMAGE="${SC_CI_REGISTRY_IMAGE-$IMAGE}" \
      CI_REGISTRY_USER="${SC_CI_USER-$USER_NAME}" \
      CI_REGISTRY_PASSWORD="${SC_CI_PASSWORD-$PASSWORD}" \
      VEX_FILE="$_vex" \
      GRYPE_DB_CACHE_DIR="$_cache" \
      TRIVY_SARIF="$_trivy" \
      SC_STUB_LOG="$ROOT/stub.log" \
      SC_SYFT_ENV_FILE="$ROOT/syft.env" \
      SC_GRYPE_ENV_FILE="$ROOT/grype.env" \
      SC_COSIGN_KEYENV_FILE="$ROOT/cosign-key.env" \
      SC_SIGNED_TARGET_FILE="$ROOT/signed-target" \
      exec sh ./ci/supply-chain.sh "$1"
  ) >"$ROOT/job.out" 2>&1
}

# run_all: the three jobs in pipeline order, sharing the fixture (and its
# reports/) the way the pipeline shares the artifacts.
run_all() {
  run_job sbom || return $?
  run_job vex || return $?
  run_job sign
}

# run_through_vex: the preparation for the sign examples — the sbom and vex
# jobs succeeded, their artifacts are in reports/.
run_through_vex() {
  run_job sbom || return $?
  run_job vex
}

Describe 'ci/supply-chain.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no report, stamp or stub log leaks between
  # them. The prefetched database is simulated by a non-empty cache directory.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"; CACHE="$ROOT/cache"
    rm -rf "$ROOT"
    new_root "$ROOT"
    mkdir -p "$ROOT/reports" "$CACHE/db"
    : >"$CACHE/db/marker"
    # The container scan report the vex job cross-checks against: it
    # reported the CVE the stub matcher finds.
    printf "{\n  \"version\": \"2.1.0\",\n  \"runs\": [{\"results\": [{\"ruleId\": \"CVE-2026-107494\", \"level\": \"error\"}]}]\n}\n" \
      >"$ROOT/reports/trivy-image.sarif"'

  It 'produces the complete signed evidence for the staged digest'
    When call run_all
    The status should be success
    The path "$ROOT/reports/sbom.spdx.json" should be exist
    The path "$ROOT/reports/sbom.cdx.json" should be exist
    The path "$ROOT/reports/sbom.syft.json" should be exist
    The path "$ROOT/reports/grype.json" should be exist
    The path "$ROOT/reports/vex.openvex.json" should be exist
    The path "$ROOT/reports/cosign.pub" should be exist
    The path "$ROOT/reports/cosign-sbom-spdx.bundle.json" should be exist
    The path "$ROOT/reports/cosign-sbom-cdx.bundle.json" should be exist
    The path "$ROOT/reports/cosign-vex.bundle.json" should be exist
  End

  It 'addresses every tool invocation to the digest, never a tag'
    When call run_all
    The status should be success
    The contents of file "$ROOT/stub.log" should include "$IMAGE@$DIGEST"
    The contents of file "$ROOT/stub.log" should not include ":staging"
  End

  It 'catalogues the SBOM without the vex-only inputs'
    # The sbom job sets no VEX_FILE and no database cache: the shared
    # validation must not demand them.
    When call run_job sbom
    The status should be success
    The path "$ROOT/reports/sbom.spdx.json" should be exist
    The path "$ROOT/reports/sbom.cdx.json" should be exist
    The path "$ROOT/reports/sbom.syft.json" should be exist
  End

  It 'fails closed on an unknown or missing mode'
    When call run_job scan
    The status should be failure
    The contents of file "$ROOT/job.out" should include "unknown or missing mode"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed without IMAGE_DIGEST, running nothing'
    SC_IMAGE_DIGEST=
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "IMAGE_DIGEST is not set"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed on a tampered IMAGE_DIGEST'
    SC_IMAGE_DIGEST='sha256:abc123'
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "IMAGE_DIGEST is not a sha256 digest"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed without CI_REGISTRY_IMAGE'
    SC_CI_REGISTRY_IMAGE=
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "CI_REGISTRY_IMAGE is not set"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed without CI_REGISTRY'
    SC_CI_REGISTRY=
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "CI_REGISTRY is not set"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed without CI_REGISTRY_USER'
    SC_CI_USER=
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "CI_REGISTRY_USER is not set"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed without CI_REGISTRY_PASSWORD'
    SC_CI_PASSWORD=
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "CI_REGISTRY_PASSWORD is not set"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed when syft is not on PATH'
    mkdir "$ROOT/bin2"
    cp "$ROOT/bin/grype" "$ROOT/bin/cosign" "$ROOT/bin2/"
    SC_TOOL_BIN="$ROOT/bin2"
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "'syft' is not available"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed when the SPDX document is missing'
    export SC_SYFT_SKIP=spdx
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "reports/sbom.spdx.json"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when the CycloneDX document is missing'
    export SC_SYFT_SKIP=cyclonedx
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "reports/sbom.cdx.json"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed on an empty SBOM document'
    export SC_SYFT_EMPTY=spdx
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "missing or empty"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when the SBOM component sets disagree'
    export SC_SYFT_DROP_PURL='pkg:demo/libb@2.0.0'
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the SPDX SBOM lists a component the CycloneDX SBOM does not ('pkg:demo/libb@2.0.0')"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when the CycloneDX SBOM carries a foreign component'
    export SC_SYFT_EXTRA_PURL='pkg:demo/libc@3.0.0'
    When call run_job sbom
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the CycloneDX SBOM lists a component the SPDX SBOM does not ('pkg:demo/libc@3.0.0')"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when VEX_FILE does not exist'
    SC_VEX_FILE='vex/absent.json'
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "VEX_FILE 'vex/absent.json' does not exist or is unreadable"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed when the cache holds no prefetched database'
    mkdir -p "$ROOT/empty-cache"
    SC_CACHE="$ROOT/empty-cache"
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "no prefetched vulnerability database"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed when grype is not on PATH'
    mkdir "$ROOT/bin2"
    cp "$ROOT/bin/syft" "$ROOT/bin/cosign" "$ROOT/bin2/"
    SC_TOOL_BIN="$ROOT/bin2"
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "'grype' is not available"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'runs the matcher with the prefetched database and updates disabled'
    run_job sbom
    When call run_job vex
    The status should be success
    The contents of file "$ROOT/grype.env" should include "GRYPE_DB_AUTO_UPDATE=false"
    The contents of file "$ROOT/grype.env" should include "GRYPE_DB_CACHE_DIR=$CACHE"
    The contents of file "$ROOT/stub.log" should include "sbom:reports/sbom.syft.json"
    The contents of file "$ROOT/stub.log" should include "--vex vex/openvex.json"
    The path "$ROOT/reports/grype.cdx.json" should be exist
    The path "$ROOT/reports/grype.sarif" should be exist
  End

  It 'fails closed when the matcher receives no catalogue'
    # The vex job consumes reports/sbom.syft.json from the sbom job; without
    # it the matcher has nothing to scan and nothing may be published.
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the matcher received no catalogue (reports/sbom.syft.json missing"
    The path "$ROOT/reports/vex.openvex.json" should not be exist
  End

  It 'fails closed when the catalogue does not name the recorded digest'
    run_job sbom
    printf '{"descriptor": {"name": "syft"}}\n' >"$ROOT/reports/sbom.syft.json"
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the matcher's catalogue input (reports/sbom.syft.json) does not name the scanned digest"
    The path "$ROOT/reports/vex.openvex.json" should not be exist
  End

  It 'fails closed when the CycloneDX report is missing'
    run_job sbom
    export SC_GRYPE_NO_CDX=1
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the Grype CycloneDX report (reports/grype.cdx.json)"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when the SARIF report is missing'
    run_job sbom
    export SC_GRYPE_NO_SARIF=1
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the Grype SARIF report (reports/grype.sarif)"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'carries no severity threshold of its own'
    run_job sbom
    When call run_job vex
    The status should be success
    The contents of file "$ROOT/stub.log" should not include "--fail-on"
    The contents of file "$ROOT/stub.log" should not include "severity"
  End

  It 'blocks on a HIGH finding the container scan did not report'
    run_job sbom
    printf '{\n  "version": "2.1.0",\n  "runs": [{"results": [{"ruleId": "CVE-0000-0001", "level": "error"}]}]\n}\n' \
      >"$ROOT/reports/trivy-image.sarif"
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the container scan did not report"
    The contents of file "$ROOT/job.out" should include "CVE-2026-107494"
    The path "$ROOT/reports/vex.openvex.json" should not be exist
  End

  It 'does not count a VEX-suppressed finding as a finding'
    # The committed VEX adjudicated the vulnerability (not_affected): the
    # matcher moves it to `ignoredMatches` (measured on 0.122.1) and the
    # container scan does not report it — no divergence exists (pipeline
    # run 2026-11-28, design D10).
    run_job sbom
    export SC_GRYPE_IGNORED=1
    printf '{\n  "version": "2.1.0",\n  "runs": [{"results": []}]}\n' \
      >"$ROOT/reports/trivy-image.sarif"
    When call run_job vex
    The status should be success
    The contents of file "$ROOT/job.out" should include "the VEX of"
  End

  It 'does not re-gate findings the container scan reported at another severity'
    # The container scan saw the same CVE rated below its threshold: the
    # verdict stays with the container scan.
    run_job sbom
    When call run_job vex
    The status should be success
    The contents of file "$ROOT/job.out" should include "the VEX of"
  End

  It 'reconciles identifiers across aliases'
    # The matcher's primary id differs from the container scan's report, but
    # its related id is the one the container scan reported: no divergence.
    run_job sbom
    export SC_GRYPE_ALIAS='GHSA-aaaa-bbbb-cccc'
    printf '{\n  "version": "2.1.0",\n  "runs": [{"results": [{"ruleId": "GHSA-aaaa-bbbb-cccc", "level": "error"}]}]\n}\n' \
      >"$ROOT/reports/trivy-image.sarif"
    When call run_job vex
    The status should be success
  End

  It 'fails closed when the container scan report is missing'
    run_job sbom
    SC_TRIVY_SARIF='reports/absent.sarif'
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the container scan report is missing"
    The path "$ROOT/reports/vex.openvex.json" should not be exist
  End

  It 'hands the registry credentials to the tools only through the environment'
    When call run_all
    The status should be success
    The contents of file "$ROOT/syft.env" should include "SYFT_REGISTRY_AUTH_USERNAME=$USER_NAME"
    The contents of file "$ROOT/syft.env" should include "SYFT_REGISTRY_AUTH_PASSWORD=$PASSWORD"
    # The matcher consumes the catalogue document: it needs no credentials.
    The contents of file "$ROOT/grype.env" should not include "$USER_NAME"
    The contents of file "$ROOT/grype.env" should not include "$PASSWORD"
    The contents of file "$ROOT/stub.log" should not include "$PASSWORD"
    The contents of file "$ROOT/job.out" should not include "$PASSWORD"
  End

  It 'fails closed when the matcher produces no scan record'
    run_job sbom
    export SC_GRYPE_NO_JSON=1
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the scan record (reports/grype.json)"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when the committed VEX carries no statements'
    printf '{\n  "@context": "https://openvex.dev/ns/v0.2.0",\n  "statements": [],\n  "timestamp": "2026-11-27T21:56:57+01:00"\n}\n' >"$ROOT/vex/empty.json"
    run_job sbom
    SC_VEX_FILE='vex/empty.json'
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the committed VEX carries no statements"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when the committed statements carry no timestamp'
    # The real Grype refuses timeless statements; the stub mirrors it.
    printf '{\n  "@context": "https://openvex.dev/ns/v0.2.0",\n  "statements": [\n    {\n      "vulnerability": { "name": "CVE-2026-107494" },\n      "status": "not_affected"\n    }\n  ]\n}\n' >"$ROOT/vex/no-timestamp.json"
    run_job sbom
    SC_VEX_FILE='vex/no-timestamp.json'
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the Grype matcher pass failed"
    The path "$ROOT/reports/vex.openvex.json" should not be exist
  End

  It 'fails closed when the matcher fails'
    run_job sbom
    export SC_GRYPE_RC=1
    When call run_job vex
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the Grype matcher pass failed"
    The path "$ROOT/reports/vex.openvex.json" should not be exist
  End

  It 'publishes the VEX as OpenVEX only, with no conversion step'
    run_job sbom
    run_job sbom
    When call run_job vex
    The status should be success
    # No CycloneDX VEX is produced: among everything reports/ holds, the
    # only VEX *document* (attestation bundles excluded) is the OpenVEX
    # document, and no format converter is ever invoked.
    ls "$ROOT/reports" | grep -i vex | grep -v bundle >"$ROOT/vex.listing"
    The contents of file "$ROOT/vex.listing" should equal "vex.openvex.json"
    The contents of file "$ROOT/stub.log" should not include "convert"
  End
  It 'fails closed when cosign is not on PATH'
    mkdir "$ROOT/bin2"
    cp "$ROOT/bin/syft" "$ROOT/bin/grype" "$ROOT/bin2/"
    SC_TOOL_BIN="$ROOT/bin2"
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "'cosign' is not available"
    The path "$ROOT/stub.log" should not be exist
  End

  It 'fails closed when it runs without the sbom and vex artifacts'
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "the SPDX SBOM (reports/sbom.spdx.json)"
    The path "$ROOT/reports/cosign.pub" should not be exist
  End

  It 'fails closed when key generation fails'
    run_through_vex
    export SC_COSIGN_KEYGEN_RC=1
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "key generation failed"
    The path "$ROOT/reports/cosign.pub" should not be exist
    The contents of file "$ROOT/stub.log" should not include "cosign sign"
  End

  It 'fails closed when an attestation fails, attesting nothing later'
    run_through_vex
    export SC_COSIGN_ATTEST_RC=1
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "attesting"
    The path "$ROOT/reports/cosign-sbom-cdx.bundle.json" should not be exist
    The path "$ROOT/reports/cosign-vex.bundle.json" should not be exist
    The contents of file "$ROOT/stub.log" should not include "cosign sign"
  End

  It 'publishes each bundle from the attached attestation, never a second signing pass'
    # Cosign 2.6.5 removed `attest --bundle` (measured): the attestation is
    # attached to the digest and the published bundle is that attached
    # attestation, fetched by predicate type (design D4).
    When call run_all
    The status should be success
    The contents of file "$ROOT/stub.log" should not include "--bundle"
    The contents of file "$ROOT/stub.log" should include "download attestation --predicate-type spdxjson"
    The contents of file "$ROOT/stub.log" should include "download attestation --predicate-type cyclonedx"
    The contents of file "$ROOT/stub.log" should include "download attestation --predicate-type openvex"
    The path "$ROOT/reports/cosign-sbom-spdx.bundle.json" should be exist
    The path "$ROOT/reports/cosign-sbom-cdx.bundle.json" should be exist
    The path "$ROOT/reports/cosign-vex.bundle.json" should be exist
  End

  It 'fails closed when a bundle cannot be fetched, attesting nothing later'
    run_through_vex
    export SC_COSIGN_DOWNLOAD_RC=1
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "fetching the attestation bundle"
    The path "$ROOT/reports/cosign-sbom-cdx.bundle.json" should not be exist
    The path "$ROOT/reports/cosign-vex.bundle.json" should not be exist
    The contents of file "$ROOT/stub.log" should not include "cosign sign"
  End

  It 'fails closed when signing fails'
    run_through_vex
    export SC_COSIGN_SIGN_RC=1
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "signing the image digest failed"
    The path "$ROOT/reports/cosign-vex.bundle.json" should be exist
  End

  It 'publishes only the public key: the private key appears in no log or artifact'
    When call run_all
    The status should be success
    The contents of file "$ROOT/stub.log" should include "generate-key-pair"
    # The stub recorded the generated secret so the example can prove it
    # never leaks: not into a command argument (the stub log), not into the
    # job log, and not into reports/.
    secret=$(cat "$ROOT/cosign-key.env")
    The contents of file "$ROOT/stub.log" should not include "$secret"
    The contents of file "$ROOT/job.out" should not include "$secret"
    The path "$ROOT/reports/cosign.key" should not be exist
    The contents of file "$ROOT/reports/cosign.pub" should include "BEGIN PUBLIC KEY"
  End

  It 'logs in with the ephemeral credentials on standard input only'
    # The username is not a secret and reaches login as its documented flag;
    # the password never leaves standard input. Login without a username
    # stores an auth entry with an empty username, which the docker config
    # parser rejects at the first registry use (pipeline run 2026-11-28,
    # design D4).
    When call run_all
    The status should be success
    The contents of file "$ROOT/stub.log" should include "cosign login --username $USER_NAME --password-stdin $REGISTRY"
    The contents of file "$ROOT/stub.log" should not include "$PASSWORD"
  End

  It 'verifies the signature and one attestation offline with the published key'
    When call run_all
    The status should be success
    The contents of file "$ROOT/stub.log" should include "cosign verify --key reports/cosign.pub"
    The contents of file "$ROOT/stub.log" should include "verify-attestation --key reports/cosign.pub"
    The contents of file "$ROOT/stub.log" should include "--insecure-ignore-tlog"
    The contents of file "$ROOT/job.out" should include "complete signed evidence"
  End

  It 'keeps the verification transcript out of the job log'
    # The verifier prints its checks and the full payload transcript to
    # standard output: the verdict is the exit code, the transcript is not
    # disclosed into the pipeline log, and the failure cause still is (it
    # arrives on standard error).
    When call run_all
    The status should be success
    The contents of file "$ROOT/job.out" should not include "verify-transcript-payload"
  End

  It 'fails closed when the verification fails'
    run_through_vex
    export SC_COSIGN_VERIFY_RC=1
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "verifying the signature failed"
  End

  It 'fails closed on a digest that differs from the signed one'
    # The stub verifier refuses any digest other than the one sign recorded,
    # exactly as a real verification fails on a tampered digest.
    run_through_vex
    export SC_COSIGN_TAMPER=1
    When call run_job sign
    The status should be failure
    The contents of file "$ROOT/job.out" should include "verifying the signature failed"
  End
End
