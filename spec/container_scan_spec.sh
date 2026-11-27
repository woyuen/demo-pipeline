#!/bin/sh
# Hermetic specs for the container scan gate (ci/container-scan.sh): it scans
# the staged image by digest, as stored in the registry — never a rebuilt
# image and never a tag — with the prefetched vulnerability database, and
# never a download. The blocking policy is the SCA gate's: block on
# CRITICAL/HIGH unless a VEX statement or a .trivyignore entry justifies the
# finding, keep every severity in the reports, and fail closed on scan
# errors, missing reports, an absent VEX file and an empty cache. The
# scanner receives the per-job registry credentials through its documented
# environment variables; the password value appears nowhere.
#
# The scan target is the staged digest (design D1, D2); the chosen command is:
#   trivy image "<registry image path>@sha256:$IMAGE_DIGEST" --scanners vuln \
#     --ignorefile .trivyignore --cache-dir "$TRIVY_CACHE_DIR" --skip-db-update
# The scanner is a stub on PATH (canned reports, controllable verdict), so no
# network, no registry and no database are involved.
#
# Each example builds a throwaway repository root out of a copy of ci/ (the
# script resolves the root from its own location), so the real checkout is
# never scanned and no fixture can leak a finding into another example.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

HEX64=$(printf 'a%.0s' $(seq 1 64))
DIGEST="sha256:$HEX64"
SECRET='sup3rs3cret-registry-password'
IMAGE_PATH='registry.test/group/project'

# new_root DIR CACHE: the gate, its library, a stub trivy, the committed
# ignore file and a cache holding a database, as the real checkout does.
new_root() {
  mkdir -p "$1/ci" "$1/bin" "$1/reports" "$2/db"
  : >"$2/db/trivy.db"  # the prefetched database the vuln-db job leaves behind
  cp "$REPO_ROOT/ci/container-scan.sh" "$REPO_ROOT/ci/lib.sh" "$1/ci/"
  cat >"$1/bin/trivy" <<'STUB'
#!/bin/sh
# Stub scanner: records every invocation (and whether the registry
# credentials reached it through the documented environment variables — the
# values themselves are never logged), writes canned reports and returns a
# controllable verdict. Knobs (env):
#   STUB_LOG          file every invocation line is appended to
#   STUB_SEVERITY     severity of the canned finding (empty: clean image)
#   STUB_VERDICT_RC   forces the verdict-pass exit code (overrides the default)
#   STUB_REPORT_RC    exit code of the report passes (default 0)
#   STUB_NO_REPORTS   when set, nothing is written to --output targets
# The verdict pass is the invocation that carries --exit-code; --vex and an
# ignore file listing the canned finding both suppress it, as trivy would.
: "${STUB_LOG:?STUB_LOG must be set}"
printf 'TRIVY_USERNAME %s TRIVY_PASSWORD %s\n' \
  "$([ -n "${TRIVY_USERNAME:-}" ] && echo set || echo unset)" \
  "$([ -n "${TRIVY_PASSWORD:-}" ] && echo set || echo unset)" >>"$STUB_LOG"
printf '%s\n' "$*" >>"$STUB_LOG"

is_verdict=false
out=
fmt=
prev=
for arg in "$@"; do
  [ "$arg" = --exit-code ] && is_verdict=true
  [ "$prev" = --output ] && out=$arg
  [ "$prev" = --format ] && fmt=$arg
  prev=$arg
done

if [ -n "$out" ] && [ -z "${STUB_NO_REPORTS:-}" ]; then
  if [ "$fmt" = sarif ] && [ -n "${STUB_SEVERITY:-}" ]; then
    printf '{"runs":[{"results":[{"ruleId":"CVE-2099-0001","level":"error","message":{"text":"CVE-2099-0001 %s in base image"}}]}]}\n' \
      "$STUB_SEVERITY" >"$out"
  else
    printf '{"stub":"report"}\n' >"$out"
  fi
fi

if [ "$is_verdict" = true ]; then
  if [ -n "${STUB_VERDICT_RC:-}" ]; then
    exit "$STUB_VERDICT_RC"
  fi
  case $* in
    *--vex*) exit 0 ;;
  esac
  if [ -n "${STUB_SEVERITY:-}" ]; then
    prev=
    for arg in "$@"; do
      if [ "$prev" = --ignorefile ] && grep -q '^CVE-2099-0001$' "$arg" 2>/dev/null; then
        exit 0
      fi
      prev=$arg
    done
    case $STUB_SEVERITY in
      CRITICAL | HIGH) exit 1 ;;
    esac
  fi
  exit 0
fi
exit "${STUB_REPORT_RC:-0}"
STUB
  chmod +x "$1/bin/trivy"
  cat >"$1/.trivyignore" <<'IGNORE'
# The exclusion list of both Trivy gates: one entry per line, '#' comments
# and blank lines allowed, every entry with its justification beside it.
IGNORE
}

# run_gate [ASSIGNMENT ...]: runs the gate from inside the fixture, as the CI
# job runs it from the repository root. Extra arguments are environment
# assignments; an empty string unsets the variable for fail-closed examples.
# Scanner chatter is dropped, but a failure keeps its diagnostics in
# "$ROOT/gate.err".
run_gate() {
  (
    cd "$ROOT" && exec env \
      PATH="$ROOT/bin:$PATH" \
      TRIVY_CACHE_DIR="$CACHE" \
      IMAGE_DIGEST="$DIGEST" \
      CI_REGISTRY_IMAGE="$IMAGE_PATH" \
      CI_REGISTRY_USER="ci-user" \
      CI_REGISTRY_PASSWORD="$SECRET" \
      STUB_LOG="$ROOT/trivy.log" \
      "$@" \
      sh ./ci/container-scan.sh
  ) >/dev/null 2>"$ROOT/gate.err"
}

Describe 'ci/container-scan.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no report, stamp or stub log leaks between
  # them.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"; CACHE="$ROOT/cache"
    rm -rf "$ROOT"
    new_root "$ROOT" "$CACHE"'

  Describe 'the scanned image'
    It 'scans the staged digest reference, never a rebuilt image or a tag'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/trivy.log" should include "$IMAGE_PATH@sha256:$HEX64"
      The contents of file "$ROOT/trivy.log" should not include ":staging"
      The contents of file "$ROOT/trivy.log" should not include "latest"
    End

    It 'fails closed when no digest was recorded for the image'
      When call run_gate IMAGE_DIGEST=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "IMAGE_DIGEST"
      The path "$ROOT/trivy.log" should not be exist
    End

    It 'fails closed when the registry image path is missing'
      When call run_gate CI_REGISTRY_IMAGE=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY_IMAGE"
      The path "$ROOT/trivy.log" should not be exist
    End

    It 'receives the per-job credentials through the documented variables'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/trivy.log" should include "TRIVY_USERNAME set TRIVY_PASSWORD set"
    End

    It 'fails closed when the registry credentials are missing'
      When call run_gate CI_REGISTRY_PASSWORD=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY_PASSWORD"
      The path "$ROOT/trivy.log" should not be exist
    End
  End

  Describe 'clean image'
    It 'exits 0 and writes the SARIF report'
      When call run_gate
      The status should be success
      The path "$ROOT/reports/trivy-image.sarif" should be file
    End
  End

  Describe 'blocking policy'
    It 'blocks on a HIGH finding and names it in the report'
      When call run_gate STUB_SEVERITY=HIGH
      The status should be failure
      The contents of file "$ROOT/reports/trivy-image.sarif" should include "CVE-2099-0001"
    End

    It 'blocks on a CRITICAL finding and names it in the report'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      The contents of file "$ROOT/reports/trivy-image.sarif" should include "CVE-2099-0001"
    End

    It 'reports a MEDIUM finding without blocking and keeps it'
      When call run_gate STUB_SEVERITY=MEDIUM
      The status should be success
      The contents of file "$ROOT/reports/trivy-image.sarif" should include "CVE-2099-0001"
    End

    It 'blocks as a scan error when the verdict pass exits 2'
      When call run_gate STUB_SEVERITY=CRITICAL STUB_VERDICT_RC=2
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "scan error"
    End
  End

  Describe 'report evidence'
    It 'fails closed when a blocking outcome left no report'
      When call run_gate STUB_SEVERITY=CRITICAL STUB_NO_REPORTS=1
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "reports/trivy-image.sarif"
    End
  End

  Describe 'VEX justification'
    It 'does not block a finding a VEX statement justifies'
      printf '{"vex":true}\n' >"$ROOT/vex.json"
      When call run_gate STUB_SEVERITY=CRITICAL VEX_FILE="$ROOT/vex.json"
      The status should be success
      The contents of file "$ROOT/trivy.log" should include "--vex $ROOT/vex.json"
    End

    It 'fails closed when the configured VEX_FILE does not exist'
      When call run_gate STUB_SEVERITY=CRITICAL VEX_FILE="$ROOT/missing.json"
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "VEX_FILE"
    End
  End

  Describe 'ignore file'
    It 'does not block an ignored finding'
      printf '# not shipped in the runtime image\nCVE-2099-0001\n' >"$ROOT/.trivyignore"
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be success
    End

    It 'fails closed and names the file when .trivyignore is missing'
      rm "$ROOT/.trivyignore"
      When call run_gate
      The status should be failure
      The contents of file "$ROOT/gate.err" should include ".trivyignore"
    End
  End

  Describe 'vulnerability database'
    It 'fails closed when the cache holds no database'
      rm -rf "$CACHE/db"
      When call run_gate
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "database"
    End
  End

  Describe 'scanner invocation'
    It 'runs the verdict pass with the blocking severities and --exit-code 1'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      grep -- '--exit-code' "$ROOT/trivy.log" >"$ROOT/verdict-invocation" || true
      The contents of file "$ROOT/verdict-invocation" should include "--scanners vuln"
      The contents of file "$ROOT/verdict-invocation" should include "--severity CRITICAL,HIGH"
      The contents of file "$ROOT/verdict-invocation" should include "--exit-code 1"
    End

    It 'keeps every severity in the report passes'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      grep -v -- '--exit-code' "$ROOT/trivy.log" >"$ROOT/report-invocations" || true
      The contents of file "$ROOT/report-invocations" should include "--format json --output reports/trivy-image.json"
      The contents of file "$ROOT/report-invocations" should include "--format sarif --output reports/trivy-image.sarif"
      The contents of file "$ROOT/report-invocations" should not include "--severity"
    End

    It 'passes the committed ignore file to every invocation'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      grep -v -- '--ignorefile' "$ROOT/trivy.log" >"$ROOT/without-ignorefile" || true
      The contents of file "$ROOT/without-ignorefile" should not include "--scanners vuln"
      The contents of file "$ROOT/trivy.log" should include "--ignorefile $ROOT/.trivyignore"
    End

    It 'never downloads a database'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/trivy.log" should include "--skip-db-update"
    End
  End

  Describe 'credential hygiene'
    It 'keeps the registry credential out of arguments, output and artifacts'
      When call run_gate
      The status should be success
      grep -r -F "$SECRET" "$ROOT" >"$SHELLSPEC_TMPBASE/leak-scan" || true
      The contents of file "$SHELLSPEC_TMPBASE/leak-scan" should not include "$SECRET"
    End
  End
End
