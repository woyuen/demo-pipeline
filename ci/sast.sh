#!/bin/sh
# Static analysis gate: one Semgrep scan, deliberately minimal so it can be
# imported as-is in any pipeline. It runs inside the official semgrep image
# (CI) and under `mise exec --` locally (lefthook); it relies only on
# semgrep, git and a POSIX shell.
# Inputs, all optional:
#   arguments            paths to scan (lefthook pre-commit passes the staged
#                        files); none: the whole working tree, with
#                        gitignored paths skipped by Semgrep's default and
#                        documentation (*.md) excluded — SAST rules target
#                        code, prose triggers false positives (a quoted
#                        package-manager command in a spec, for instance)
#   BASELINE_COMMIT      diff-scan baseline injected by the caller (in CI the
#                        platform provides it; locally ci/baseline-commit.sh
#                        resolves it): only findings on code changed since it
#                        are reported; absent: everything
#   SAST_BLOCKING=false  record findings without failing (legacy adoption);
#                        anything else runs with --error
# One rule set built by ci/semgrep-rules.sh serves both modes: the mode is
# only --error. The report is reports/semgrep.sarif, written in both modes.
# The verdict is the scanner's exit code: 0 clean, 1 findings in blocking
# mode, >= 2 scan error (fails closed).
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports

if [ "$#" -eq 0 ]; then
  set -- .
fi
if [ -n "${BASELINE_COMMIT:-}" ]; then
  set -- --baseline-commit "$BASELINE_COMMIT" "$@"
fi
if [ "${SAST_BLOCKING:-true}" != false ]; then
  set -- --error "$@"
fi
set -- scan \
  --config "$(ci/semgrep-rules.sh)" \
  --metrics=off --no-rewrite-rule-ids --sarif --output reports/semgrep.sarif \
  --exclude '*.md' \
  "$@"
exec semgrep "$@"
