#!/bin/sh
# Hermetic specs for the image build script (ci/docker-build.sh): it builds
# the production image from the repository Dockerfile, pushes it to the
# project registry under the `staging` tag, and records the digest the
# registry retained for that push in two report artifacts — the digest every
# later job consumes (design D2; the local record digest mutates on copy).
# The password reaches buildah on standard input and appears nowhere else.
# The build tool is a stub on PATH (controllable exit codes, canned digest),
# so no network and no container are involved.
#
# Each example builds a throwaway repository root out of a copy of ci/ and
# the real Dockerfile (the script resolves the root from its own location),
# so the real checkout is never built and no fixture leaks into another
# example.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

HEX64=$(printf 'a%.0s' $(seq 1 64))
DIGEST="sha256:$HEX64"
COMMIT=$(printf 'c%.0s' $(seq 1 40))
SECRET='sup3rs3cret-registry-password'
REGISTRY='registry.test'
IMAGE_PATH='registry.test/group/project'

# new_root DIR: the build script, its library, the real Dockerfile and a stub
# buildah, as the CI job's checkout would provide them.
new_root() {
  mkdir -p "$1/ci" "$1/bin"
  cp "$REPO_ROOT/ci/docker-build.sh" "$REPO_ROOT/ci/lib.sh" "$1/ci/"
  cp "$REPO_ROOT/Dockerfile" "$1/"
  cat >"$1/bin/buildah" <<'STUB'
#!/bin/sh
# Stub buildah: records every invocation (and, for login, the byte count read
# from standard input — never the bytes), writes the pushed digest to
# --digestfile and returns controllable results. Knobs (env):
#   STUB_LOG            file every invocation line is appended to
#   STUB_BUILD_RC       exit code of the build subcommand (default 0)
#   STUB_LOGIN_RC       exit code of the login subcommand (default 0)
#   STUB_PUSH_RC        exit code of the push subcommand (default 0)
#   STUB_DIGEST_DEFAULT digest written to the --digestfile target (required)
#   STUB_NO_DIGEST      when set, the digest file is written empty
: "${STUB_LOG:?STUB_LOG must be set}"
: "${STUB_DIGEST_DEFAULT:?STUB_DIGEST_DEFAULT must be set}"
printf '%s\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  build) exit "${STUB_BUILD_RC:-0}" ;;
  login)
    stdin_bytes=$(wc -c | tr -d '[:space:]')
    printf 'login stdin bytes: %s\n' "$stdin_bytes" >>"$STUB_LOG"
    exit "${STUB_LOGIN_RC:-0}"
    ;;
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

# run_gate [ASSIGNMENT ...]: runs the build script from inside the fixture, as
# the CI job runs it from the repository root. Extra arguments are environment
# assignments; an empty string unsets the variable for fail-closed examples.
# stdout and stderr are kept for the leak assertions.
run_gate() {
  (
    cd "$ROOT" && exec env \
      PATH="$ROOT/bin:$PATH" \
      STUB_LOG="$ROOT/buildah.log" \
      STUB_DIGEST_DEFAULT="$DIGEST" \
      CI_REGISTRY="$REGISTRY" \
      CI_REGISTRY_IMAGE="$IMAGE_PATH" \
      CI_REGISTRY_USER="ci-user" \
      CI_REGISTRY_PASSWORD="$SECRET" \
      "$@" \
      sh ./ci/docker-build.sh
  ) >"$ROOT/gate.out" 2>"$ROOT/gate.err"
}

Describe 'ci/docker-build.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no stub log or artifact leaks between them.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"
    rm -rf "$ROOT"
    new_root "$ROOT"'

  Describe 'prerequisites'
    It 'fails closed when the Dockerfile is missing and builds nothing'
      rm "$ROOT/Dockerfile"
      When call run_gate
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "Dockerfile"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the build tool is missing and builds nothing'
      When call run_gate PATH=/usr/bin:/bin
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "buildah"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the registry address is missing'
      When call run_gate CI_REGISTRY=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY"
      The path "$ROOT/buildah.log" should not be exist
    End

    It 'fails closed when the registry image path is missing'
      When call run_gate CI_REGISTRY_IMAGE=
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "CI_REGISTRY_IMAGE"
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
  End

  Describe 'staging push'
    It 'fails closed on a build error and writes no digest artifact'
      When call run_gate STUB_BUILD_RC=1
      The status should be failure
      The path "$ROOT/reports/image-digest.txt" should not be file
      The path "$ROOT/reports/image.env" should not be file
    End

    It 'fails closed naming the authentication failure and pushes nothing'
      When call run_gate STUB_LOGIN_RC=1
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "authentication"
      The contents of file "$ROOT/buildah.log" should not include "push"
      The path "$ROOT/reports/image-digest.txt" should not be file
    End

    It 'fails closed on a push error and writes no digest artifact'
      When call run_gate STUB_PUSH_RC=1
      The status should be failure
      The path "$ROOT/reports/image-digest.txt" should not be file
      The path "$ROOT/reports/image.env" should not be file
    End

    It 'fails closed when the push reports no digest'
      When call run_gate STUB_NO_DIGEST=1
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "digest"
      The path "$ROOT/reports/image-digest.txt" should not be file
      The path "$ROOT/reports/image.env" should not be file
    End

    It 'fails closed when the push reports a malformed digest'
      When call run_gate STUB_DIGEST_DEFAULT='not-a-digest'
      The status should be failure
      The contents of file "$ROOT/gate.err" should include "digest"
      The path "$ROOT/reports/image-digest.txt" should not be file
      The path "$ROOT/reports/image.env" should not be file
    End

    It 'records the registry-retained digest in both artifacts on success'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/reports/image-digest.txt" should include "sha256:$HEX64"
      The contents of file "$ROOT/reports/image.env" should include "IMAGE_DIGEST=sha256:$HEX64"
    End
  End

  Describe 'registry boundary'
    It 'pushes the image to the staging tag'
      When call run_gate
      The status should be success
      The contents of file "$ROOT/buildah.log" should include "docker://$IMAGE_PATH:staging"
    End

    It 'never pushes a tag other than staging'
      When call run_gate
      The status should be success
      grep 'docker://' "$ROOT/buildah.log" >"$ROOT/push-lines" || true
      The contents of file "$ROOT/push-lines" should include ":staging"
      The contents of file "$ROOT/push-lines" should not include ":$COMMIT"
      The contents of file "$ROOT/push-lines" should not include "latest"
    End

    It 'authenticates with the password on standard input'
      When call run_gate
      The status should be success
      grep 'login' "$ROOT/buildah.log" >"$ROOT/login-lines" || true
      The contents of file "$ROOT/login-lines" should include "login stdin bytes:"
      The contents of file "$ROOT/login-lines" should not include "$SECRET"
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
