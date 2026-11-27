#!/bin/sh
# Hermetic specs for the IaC gate (ci/iac.sh): the configuration scan runs in
# the configuration mode (never the image mode), excludes documentation from
# the scanned path set, blocks only on the shared blocking severities, keeps
# every severity in its report, never scans without the committed ignore
# file, needs no vulnerability database, and fails closed on scan errors.
# The scanner is a stub on PATH (canned report, controllable verdict), so no
# network is involved.
#
# Each example builds a throwaway repository root out of a copy of ci/ (the
# script resolves the root from its own location), so the real checkout is
# never scanned and no fixture can leak into another example.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

# new_root DIR: the gate, its library, a stub trivy and the committed ignore
# file, as the real checkout does. No cache: the configuration scan needs no
# vulnerability database.
new_root() {
  mkdir -p "$1/ci" "$1/bin" "$1/reports"
  cp "$REPO_ROOT/ci/iac.sh" "$REPO_ROOT/ci/lib.sh" "$1/ci/"
  cat >"$1/bin/trivy" <<'STUB'
#!/bin/sh
# Stub scanner: records every invocation, writes a canned misconfiguration
# report and returns a controllable verdict. Knobs (env):
#   STUB_LOG          file every invocation line is appended to
#   STUB_SEVERITY     severity of the canned finding (empty: clean config)
#   STUB_VERDICT_RC   forces the verdict-pass exit code (overrides the default)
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

if [ -n "$out" ]; then
  if [ "$fmt" = sarif ] && [ -n "${STUB_SEVERITY:-}" ]; then
    printf '{"runs":[{"results":[{"ruleId":"AVD-DS-0002","level":"error","message":{"text":"Dockerfile: AVD-DS-0002 %s finding"}}]}]}\n' \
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
      if [ "$prev" = --ignorefile ] && grep -q '^AVD-DS-0002$' "$arg" 2>/dev/null; then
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
exit 0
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
      STUB_LOG="$ROOT/trivy.log" \
      "$@" \
      sh ./ci/iac.sh
  ) >/dev/null 2>"$ROOT/gate.err"
}

Describe 'ci/iac.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no report or stub log leaks between them.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"
    rm -rf "$ROOT"
    new_root "$ROOT"'

  Describe 'clean configuration'
    It 'exits 0 and writes the SARIF report'
      When call run_gate
      The status should be success
      The path "$ROOT/reports/trivy-iac.sarif" should be file
    End
  End

  Describe 'blocking policy'
    It 'blocks on a HIGH Dockerfile finding and names the file'
      When call run_gate STUB_SEVERITY=HIGH
      The status should be failure
      The contents of file "$ROOT/reports/trivy-iac.sarif" should include "Dockerfile"
    End

    It 'blocks on a CRITICAL Dockerfile finding and names the file'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      The contents of file "$ROOT/reports/trivy-iac.sarif" should include "Dockerfile"
    End

    It 'reports a MEDIUM finding without blocking and keeps it'
      When call run_gate STUB_SEVERITY=MEDIUM
      The status should be success
      The contents of file "$ROOT/reports/trivy-iac.sarif" should include "Dockerfile"
    End

    It 'blocks as a scan error when the verdict pass exits 2'
      When call run_gate STUB_SEVERITY=CRITICAL STUB_VERDICT_RC=2
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "scan error"
    End
  End

  Describe 'ignore file'
    It 'does not block an ignored finding'
      printf '# the runtime image has no shell to exploit\nAVD-DS-0002\n' >"$ROOT/.trivyignore"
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

  Describe 'scan mode and scope'
    It 'scans in the configuration mode, not the image mode'
      When call run_gate STUB_SEVERITY=CRITICAL
      The status should be failure
      The contents of file "$ROOT/trivy.log" should include "config "
      The contents of file "$ROOT/trivy.log" should not include "image "
    End

    It 'excludes documentation from the scanned path set'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/trivy.log" should include "--skip-files *.md"
    End

    It 'skips tooling caches and generated outputs'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/trivy.log" should include "--skip-dirs"
      The contents of file "$ROOT/trivy.log" should include ".semgrep-cache*"
    End

    It 'declares no vulnerability database'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/trivy.log" should not include "--skip-db-update"
    End
  End
End
