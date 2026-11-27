#!/bin/sh
# Hermetic specs for the SCA gate (ci/sca.sh): the dependency scan blocks only
# on the shared blocking severities, keeps every severity in its report,
# never scans without the committed ignore file or the prefetched database,
# and fails closed on scan errors, missing reports, an absent VEX file and an
# empty cache. The scanner is a stub on PATH (canned reports, controllable
# verdict), so no network and no database are involved.
#
# Each example builds a throwaway repository root out of a copy of ci/ (the
# script resolves the root from its own location), so the real checkout is
# never scanned and no fixture can leak a finding into another example.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

# new_root DIR CACHE: the gate, its library, a stub trivy, the committed
# ignore file and a cache holding a database, as the real checkout does.
new_root() {
  mkdir -p "$1/ci" "$1/bin" "$1/reports" "$2/db"
  : >"$2/db/trivy.db"  # the prefetched database the vuln-db job leaves behind
  cp "$REPO_ROOT/ci/sca.sh" "$REPO_ROOT/ci/lib.sh" "$1/ci/"
  cat >"$1/bin/trivy" <<'STUB'
#!/bin/sh
# Stub scanner: records every invocation, writes canned reports and returns a
# controllable verdict. Knobs (env):
#   STUB_LOG          file every invocation line is appended to
#   STUB_SEVERITY     severity of the canned finding (empty: clean graph)
#   STUB_VERDICT_RC   forces the verdict-pass exit code (overrides the default)
#   STUB_REPORT_RC    exit code of the report passes (default 0)
#   STUB_NO_REPORTS   when set, nothing is written to --output targets
# The verdict pass is the invocation that carries --exit-code; --vex and an
# ignore file listing the canned finding both suppress it, as trivy would.
: "${STUB_LOG:?STUB_LOG must be set}"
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
    printf '{"runs":[{"results":[{"ruleId":"CVE-2099-0001","level":"error","message":{"text":"CVE-2099-0001 %s in express"}}]}]}\n' \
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
# assignments for the stub. Scanner chatter is dropped, but a failure keeps
# its diagnostics in "$ROOT/gate.err".
run_gate() {
  (
    cd "$ROOT" && exec env \
      PATH="$ROOT/bin:$PATH" \
      TRIVY_CACHE_DIR="$CACHE" \
      STUB_LOG="$ROOT/trivy.log" \
      "$@" \
      sh ./ci/sca.sh
  ) >/dev/null 2>"$ROOT/gate.err"
}

Describe 'ci/sca.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no report, stamp or stub log leaks between
  # them.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"; CACHE="$ROOT/cache"
    rm -rf "$ROOT"
    new_root "$ROOT" "$CACHE"'

  Describe 'clean dependency graph'
    It 'exits 0 and writes the SARIF report'
      When call run_gate
      The status should be success
      The path "$ROOT/reports/trivy-sca.sarif" should be file
    End
  End

  Describe 'blocking policy'
    It 'blocks on a HIGH finding and names it in the report'
      When call run_gate STUB_SEVERITY=HIGH
      The status should be failure
      The contents of file "$ROOT/reports/trivy-sca.sarif" should include "CVE-2099-0001"
    End

    It 'blocks on a CRITICAL finding and names it in the report'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      The contents of file "$ROOT/reports/trivy-sca.sarif" should include "CVE-2099-0001"
    End

    It 'reports a MEDIUM finding without blocking and keeps it'
      When call run_gate STUB_SEVERITY=MEDIUM
      The status should be success
      The contents of file "$ROOT/reports/trivy-sca.sarif" should include "CVE-2099-0001"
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
      The contents of file "$ROOT/gate.err" should include "reports/trivy-sca.sarif"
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
      The contents of file "$ROOT/report-invocations" should include "--format json --output reports/trivy-sca.json"
      The contents of file "$ROOT/report-invocations" should include "--format sarif --output reports/trivy-sca.sarif"
      The contents of file "$ROOT/report-invocations" should not include "--severity"
    End

    It 'passes the committed ignore file to every invocation'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      grep -v -- '--ignorefile' "$ROOT/trivy.log" >"$ROOT/without-ignorefile" || true
      The contents of file "$ROOT/without-ignorefile" should not include "--scanners vuln"
      The contents of file "$ROOT/trivy.log" should include "--ignorefile $ROOT/.trivyignore"
    End

    It 'skips tooling caches and generated outputs'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      The contents of file "$ROOT/trivy.log" should include "--skip-dirs"
      The contents of file "$ROOT/trivy.log" should include ".semgrep-cache*"
    End
  End
End
