#!/bin/sh
# Secret scanning gate: one Kingfisher scan (live validation disabled: no
# outbound call, offline by construction), deliberately minimal so it can be
# imported as-is in any pipeline — official kingfisher image in CI, under
# `mise exec --` locally. It relies only on kingfisher, git and a POSIX
# shell; the scanner's own summary is the output and its exit code the
# verdict (0 clean, 200 findings, anything else is a scan error).
# Inputs, all optional:
#   --staged             scan only the staged changes (a temporary commit is
#                        synthesized from the index and diffed against HEAD);
#                        lefthook pre-commit
#   BASELINE_COMMIT      injected by the caller: limit the scan to changes
#                        made since this commit (committed changes); absent:
#                        full git history and working tree
#   SECRETS_BLOCKING=false  record findings without failing (observe-only);
#                        anything else: blocking
# Report: reports/kingfisher.sarif, written in every mode. A scan error fails
# closed in every mode, as does a findings exit whose report went missing.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports

staged=false
if [ "${1:-}" = --staged ]; then
  staged=true
  shift
fi
if [ "$#" -gt 0 ]; then
  echo "secrets: unexpected argument '$1' (usage: ci/secrets.sh [--staged])" >&2
  exit 1
fi
# --staged and --since-commit both select a scope; Kingfisher accepts the
# combination without erroring and the resulting scope is undefined: refuse
# it rather than scan something unintended.
if [ "$staged" = true ] && [ -n "${BASELINE_COMMIT:-}" ]; then
  echo "secrets: --staged and BASELINE_COMMIT are mutually exclusive" >&2
  exit 1
fi

set -- scan . --no-validate --format sarif --output reports/kingfisher.sarif
if [ "$staged" = true ]; then
  set -- "$@" --staged
fi
if [ -n "${BASELINE_COMMIT:-}" ]; then
  set -- "$@" --since-commit "$BASELINE_COMMIT"
fi

rc=0
kingfisher "$@" || rc=$?
if [ "$rc" -eq 200 ] && [ "${SECRETS_BLOCKING:-true}" = false ] && [ -s reports/kingfisher.sarif ]; then
  exit 0
fi
[ "$rc" -eq 0 ] || exit "$rc"
[ -s reports/kingfisher.sarif ] || {
  echo "secrets: kingfisher wrote no report" >&2
  exit 1
}
