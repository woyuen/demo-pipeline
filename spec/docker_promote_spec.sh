#!/bin/sh
# Hermetic specs for the image promotion script (ci/docker-promote.sh): it
# fetches the staged image by digest, publishes it under the immutable
# `<commit SHA>` tag, and fails closed, naming both digests, when the digest
# the registry retains for the promoted tag differs from the scanned digest.
# The password reaches buildah on standard input and appears nowhere else.
# The build tool is a stub on PATH (controllable exit codes, canned digest),
# so no network and no registry are involved.
#
# Each example builds a throwaway repository root out of a copy of ci/ (the
# script resolves the root from its own location), so the real checkout is
# never touched and no fixture leaks into another example.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

HEX64=$(printf 'a%.0s' $(seq 1 64))
DIGEST="sha256:$HEX64"
OTHER_HEX64=$(printf 'b%.0s' $(seq 1 64))
OTHER_DIGEST="sha256:$OTHER_HEX64"
COMMIT=$(printf 'c%.0s' $(seq 1 40))
SECRET='sup3rs3cret-registry-password'
REGISTRY='registry.test'
IMAGE_PATH='registry.test/group/project'

# new_root DIR: the promote script, its library and a stub buildah, as the CI
# job's checkout would provide them.
new_root() {
  mkdir -p "$1/ci" "$1/bin"
  cp "$REPO_ROOT/ci/docker-promote.sh" "$REPO_ROOT/ci/lib.sh" "$1/ci/"
  cat >"$1/bin/buildah" <<'STUB'
#!/bin/sh
# Stub buildah: records every invocation (and, for login, the byte count read
# from standard input — never the bytes), writes the pushed digest to
# --digestfile and returns controllable results. Knobs (env):
#   STUB_LOG            file every invocation line is appended to
#   STUB_LOGIN_RC       exit code of the login subcommand (default 0)
#   STUB_PULL_RC        exit code of the pull subcommand (default 0)
#   STUB_PUSH_RC        exit code of the push subcommand (default 0)
#   STUB_DIGEST_DEFAULT digest written to the --digestfile target (required)
#   STUB_NO_DIGEST      when set, the digest file is written empty
: "${STUB_LOG:?STUB_LOG must be set}"
: "${STUB_DIGEST_DEFAULT:?STUB_DIGEST_DEFAULT must be set}"
printf '%s\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  login)
    stdin_bytes=$(wc -c | tr -d '[:space:]')
    printf 'login stdin bytes: %s\n' "$stdin_bytes" >>"$STUB_LOG"
    exit "${STUB_LOGIN_RC:-0}"
    ;;
  pull) exit "${STUB_PULL_RC:-0}" ;;
  push)
    prev=
    for arg in "$@"; do
      if [ "$prev" = --digestfile ] && [ -n "$arg" ]; then
        if [ -n "${STUB_NO_DIGEST:-}" ]; then
          : >"$arg"
        else
          printf '%s\n' "$STUB_DIGEST_DEFAULT" >"$arg"
        fi
      fi
      prev=$arg
    done
    exit "${STUB_PUSH_RC:-0}"
    ;;
esac
exit 0
STUB
  chmod +x "$1/bin/buildah"
}

# run_gate [ASSIGNMENT ...]: runs the promote script from inside the fixture,
# as the CI job runs it from the repository root. Extra arguments are
# environment assignments; an empty string unsets the variable for
# fail-closed examples. stdout and stderr are kept for the leak assertions.
run_gate() {
  (
    cd "$ROOT" && exec env \
      PATH="$ROOT/bin:$PATH" \
      STUB_LOG="$ROOT/buildah.log" \
      STUB_DIGEST_DEFAULT="$DIGEST" \
      IMAGE_DIGEST="$DIGEST" \
      CI_REGISTRY="$REGISTRY" \
      CI_REGISTRY_IMAGE="$IMAGE_PATH" \
      CI_REGISTRY_USER="ci-user" \
      CI_REGISTRY_PASSWORD="$SECRET" \
      CI_COMMIT_SHA="$COMMIT" \
      "$@" \
      sh ./ci/docker-promote.sh
  ) >"$ROOT/gate.out" 2>"$ROOT/gate.err"
}

Describe 'ci/docker-promote.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no stub log or artifact leaks between them.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"
    rm -rf "$ROOT"
    new_root "$ROOT"'

  Describe 'prerequisites'
    It 'fails closed when no digest was recorded for the image'
      When call run_gate IMAGE_DIGEST=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "IMAGE_DIGEST"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the registry image path is missing'
      When call run_gate CI_REGISTRY_IMAGE=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY_IMAGE"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the registry address is missing'
      When call run_gate CI_REGISTRY=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the registry user is missing'
      When call run_gate CI_REGISTRY_USER=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY_USER"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the registry password is missing'
      When call run_gate CI_REGISTRY_PASSWORD=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY_PASSWORD"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the commit under build is unknown'
      When call run_gate CI_COMMIT_SHA=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_COMMIT_SHA"
      The path "$ROOT/buildah.log" should not be exist
    End
  End

  Describe 'promotion'
    It 'fails closed naming the authentication failure and fetches nothing'
      When call run_gate STUB_LOGIN_RC=1
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "authentication"
      The contents of file "$ROOT/buildah.log" should not include "pull"
      The contents of file "$ROOT/buildah.log" should not include "push"
    End

    It 'fails closed when the digest fetch fails and pushes nothing'
      When call run_gate STUB_PULL_RC=1
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "fetch"
      The contents of file "$ROOT/buildah.log" should not include "push"
      The path "$ROOT/reports/pushed-image-digest.txt" should not be file
    End

    It 'fails closed on a push error'
      When call run_gate STUB_PUSH_RC=1
      The status should be failure
      The path "$ROOT/reports/pushed-image-digest.txt" should not be file
    End

    It 'fails closed when the push reports no digest'
      When call run_gate STUB_NO_DIGEST=1
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "digest"
      The path "$ROOT/reports/pushed-image-digest.txt" should not be file
      The path "$ROOT/reports/pushed-image.env" should not be file
    End

    It 'publishes the commit tag and both pushed-digest artifacts on success'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/buildah.log" should include "docker://$IMAGE_PATH@$DIGEST"
      The contents of file "$ROOT/buildah.log" should include "docker://$IMAGE_PATH:$COMMIT"
      The contents of file "$ROOT/reports/pushed-image-digest.txt" should include "sha256:$HEX64"
      The contents of file "$ROOT/reports/pushed-image.env" should include "PUSHED_IMAGE_DIGEST=sha256:$HEX64"
    End

    It 'never pushes a tag other than the commit tag'
      When call run_gate
      The status should be success
      grep 'docker://' "$ROOT/buildah.log" >"$ROOT/push-lines" || true
      The contents of file "$ROOT/push-lines" should include ":$COMMIT"
      The contents of file "$ROOT/push-lines" should not include "latest"
      The contents of file "$ROOT/push-lines" should not include ":staging"
    End

    It 'fails closed naming both digests when the promoted digest differs'
      When call run_gate STUB_DIGEST_DEFAULT="$OTHER_DIGEST"
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "$OTHER_DIGEST"
      The contents of file "$ROOT/gate.err" should include "$DIGEST"
      The contents of file "$ROOT/reports/pushed-image-digest.txt" should include "$OTHER_DIGEST"
    End
  End

  Describe 'credential hygiene'
    It 'keeps the registry credential out of arguments, output and artifacts'
      When call run_gate
      The status should be success
      grep 'login' "$ROOT/buildah.log" >"$ROOT/login-lines" || true
      The contents of file "$ROOT/login-lines" should include "login stdin bytes:"
      grep -r -F "$SECRET" "$ROOT" >"$SHELLSPEC_TMPBASE/leak-scan" || true
      The contents of file "$SHELLSPEC_TMPBASE/leak-scan" should not include "$SECRET"
    End
  End
End
