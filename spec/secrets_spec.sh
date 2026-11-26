#!/bin/sh
# Hermetic specs for the secret scan gate (ci/secrets.sh): the scan scope comes
# from a single committed .kingfisherignore at the repository root, tooling and
# generated paths never reach the scanner, and a missing or empty ignore file
# fails closed instead of scanning the whole checkout.
#
# Each example builds a throwaway repository root out of a copy of ci/ (the
# script resolves the root from its own location), so the real checkout is never
# scanned and no fixture can leak a finding into another example.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

# new_root DIR: a fixture root holding the gate and its library, as the real
# checkout does.
new_root() {
  mkdir -p "$1/ci" "$1/reports" "$1/src"
  cp "$REPO_ROOT/ci/secrets.sh" "$REPO_ROOT/ci/lib.sh" "$1/ci/"
}

# fake_token: a token-shaped string matching a pinned rule. It is assembled from
# two halves at runtime so this file never carries a literal a secret scanner
# would flag.
fake_token() {
  printf 'ghp_%s' '0fAGST5ohwj3Aio6ul2ncFNgdncvat1udBt1'
}

# run_gate: runs the gate from inside the fixture, as the hooks and the CI job
# do from the repository root. Scanner chatter is dropped, but a failure keeps
# its diagnostics in "$ROOT/gate.err".
run_gate() {
  (cd "$ROOT" && exec sh ./ci/secrets.sh "$@") >/dev/null 2>"$ROOT/gate.err"
}

Describe 'ci/secrets.sh'
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"; new_root "$ROOT"
    printf "# one glob per line\n\n.git\nreports\n" >"$ROOT/.kingfisherignore"'

  Describe 'fail-closed ignore file'
    It 'fails and names the file when .kingfisherignore is missing'
      rm "$ROOT/.kingfisherignore"
      When call run_gate
      The status should be failure
      The contents of file "$ROOT/gate.err" should include ".kingfisherignore"
    End

    It 'fails when .kingfisherignore has only comments and blank lines'
      printf '# no entries\n\n   \n' >"$ROOT/.kingfisherignore"
      When call run_gate
      The status should be failure
      The contents of file "$ROOT/gate.err" should include ".kingfisherignore"
    End
  End

  Describe 'scan scope'
    It 'ignores comment and blank lines and keeps path entries as excludes'
      printf '# comment\n\n.git\n\n# another\nreports\n' >"$ROOT/.kingfisherignore"
      printf 'TOKEN=%s\n' "$(fake_token)" >"$ROOT/reports/leak.ts"
      When call run_gate
      The status should be success
    End

    It 'does not report a credential held in version-control configuration'
      mkdir -p "$ROOT/.git"
      printf '[remote "origin"]\n\turl = https://user:%s@example.test/repo.git\n' "$(fake_token)" >"$ROOT/.git/config"
      When call run_gate
      The status should be success
      The path "$ROOT/reports/kingfisher.sarif" should be file
    End

    It 'does not read back its own report output'
      cp "$REPO_ROOT/reports/kingfisher.sarif" "$ROOT/reports/" 2>/dev/null || true
      When call run_gate
      The status should be success
    End

    It 'still fails on a matched string outside the excluded paths'
      printf 'TOKEN=%s\n' "$(fake_token)" >"$ROOT/src/leak.ts"
      When call run_gate
      The status should equal 200
      The path "$ROOT/reports/kingfisher.sarif" should be file
      The contents of file "$ROOT/reports/kingfisher.sarif" should include "betterleaks.github-pat"
    End

    It 'applies the same excludes to staged content'
      printf 'TOKEN=%s\n' "$(fake_token)" >"$ROOT/reports/leak.ts"
      git -C "$ROOT" init -q
      git -C "$ROOT" add -A
      git -C "$ROOT" -c user.name=spec -c user.email=spec@example.test commit -qm fixture
      When call run_gate --staged
      The status should be success
    End
  End
End
