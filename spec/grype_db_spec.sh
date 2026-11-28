#!/bin/sh
# Hermetic specs for the Grype vulnerability-database prefetch (ci/grype-db.sh):
# the database is downloaded only when the cache holds no stamp or the stamp is
# older than 18 hours, and a failed download fails the job without leaving a
# stamp, so the next run retries. Both the clock and grype are stubbed on
# PATH — the stubbed `date` prints a fixed epoch — so the 18-hour window is
# exercised without waiting, and the download without network. The prefetch
# applies no severity threshold of its own: it only makes the database
# available.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

MAX_AGE=64800  # 18 hours, in seconds — the window ci/grype-db.sh enforces

# new_root DIR: a fixture root holding the job script plus a stubbed `date`
# (prints FAKE_NOW, ignoring its format argument) and a stubbed `grype` (logs
# its arguments, controllable exit code), as the real job runs inside the
# Grype image.
new_root() {
  mkdir -p "$1/ci" "$1/bin"
  cp "$REPO_ROOT/ci/grype-db.sh" "$1/ci/"
  cat >"$1/bin/date" <<'STUB'
#!/bin/sh
# Fake clock: the specs pin "now" through FAKE_NOW (epoch seconds).
printf '%s\n' "$FAKE_NOW"
STUB
  cat >"$1/bin/grype" <<'STUB'
#!/bin/sh
# Stub matcher: records every invocation and simulates the db download.
printf '%s\n' "$*" >>"$GRYPE_STUB_LOG"
exit "${GRYPE_STUB_RC:-0}"
STUB
  chmod +x "$1/bin/date" "$1/bin/grype"
}

# run_job [GRYPE_STUB_RC]: runs the prefetch from inside the fixture, as the
# CI job runs it from the repository root. Scanner chatter is dropped, but a
# failure keeps its diagnostics in "$ROOT/job.err".
run_job() {
  (
    cd "$ROOT" && PATH="$ROOT/bin:$PATH" GRYPE_DB_CACHE_DIR="$CACHE" \
      FAKE_NOW="$NOW" GRYPE_STUB_LOG="$ROOT/grype.log" \
      GRYPE_STUB_RC="${1:-0}" exec sh ./ci/grype-db.sh
  ) >/dev/null 2>"$ROOT/job.err"
}

# write_stamp AGE: a cache stamp AGE seconds older than the faked now.
write_stamp() {
  printf '%s\n' "$((NOW - $1))" >"$CACHE/.grype-db-fetched"
}

Describe 'ci/grype-db.sh'
  # SHELLSPEC_TMPBASE is shared by the examples of a run: the sandbox root is
  # wiped before each example so no stamp or stub log leaks between them.
  BeforeEach 'ROOT="$SHELLSPEC_TMPBASE/root"; CACHE="$ROOT/cache"; NOW=1700000000
    rm -rf "$ROOT"
    new_root "$ROOT"; mkdir -p "$CACHE"'

  It 'downloads when the cache holds no stamp'
    When call run_job
    The status should be success
    The contents of file "$ROOT/grype.log" should include "db update"
    The contents of file "$CACHE/.grype-db-fetched" should equal "$NOW"
  End

  It 'reuses a stamp younger than 18 hours and downloads nothing'
    write_stamp $((MAX_AGE - 1))
    When call run_job
    The status should be success
    The path "$ROOT/grype.log" should not be exist
    The contents of file "$CACHE/.grype-db-fetched" should equal "$((NOW - MAX_AGE + 1))"
  End

  It 'downloads again when the stamp is older than 18 hours'
    write_stamp $((MAX_AGE + 1))
    When call run_job
    The status should be success
    The contents of file "$ROOT/grype.log" should include "db update"
    The contents of file "$CACHE/.grype-db-fetched" should equal "$NOW"
  End

  It 'fails and leaves no stamp when the download fails'
    When call run_job 1
    The status should be failure
    The path "$CACHE/.grype-db-fetched" should not be exist
  End

  It 'applies no severity threshold of its own'
    # The only grype invocation is the bare db update: no severity option,
    # no fail-on threshold, no image — the prefetch only makes the database
    # available and never carries a blocking rule.
    When call run_job
    The status should be success
    The contents of file "$ROOT/grype.log" should not include "--fail-on"
    The contents of file "$ROOT/grype.log" should not include "severity"
  End
End
