#!/bin/sh
# SCA gate (design D1, D2, D5, D6): one Trivy filesystem scan of the
# dependency graph declared by the committed lockfile and manifest, in three
# passes that share the ignore file, the VEX input and the prefetched
# database:
#   1. the verdict pass — a --severity-filtered run with --exit-code 1 whose
#      exit code is the blocking verdict (0 clean, 1 a finding at or above
#      the threshold, anything else a scan error that blocks in every mode);
#   2. the full JSON pass — every severity, reports/trivy-sca.json (log
#      evidence);
#   3. the SARIF pass — every severity, reports/trivy-sca.sarif (the
#      published artifact).
# The pinned aquasec/trivy image ships no jq (verified against 0.76.2), so
# the blocking verdict cannot be read back out of the full JSON without a
# hand-rolled parser: the verdict pass and the full JSON pass stay separate.
# Inputs:
#   TRIVY_CACHE_DIR          required: the prefetched vulnerability database
#                            (the vuln-db job). The scan never downloads a
#                            database itself (--skip-db-update) and fails
#                            closed when the cache holds none.
#   TRIVY_BLOCKING_SEVERITY  optional: severities that block (default
#                            CRITICAL,HIGH, shared with the IaC gate).
#   VEX_FILE                 optional: a VEX file whose statements justify
#                            findings (--vex); set but unreadable fails
#                            closed.
# .trivyignore at the repository root is passed explicitly to every pass and
# must exist; an empty file is valid (nothing ignored). Tooling caches and
# generated outputs (node_modules, .semgrep-cache, reports, ...) are outside
# the scan scope (TRIVY_SKIP_DIRS in ci/lib.sh).
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
. ./ci/lib.sh

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

ignore=$(trivy_ignore_file) || exit 1
vex=$(trivy_vex_args) || exit 1

cache_dir=${TRIVY_CACHE_DIR:-}
if [ -z "$cache_dir" ]; then
  echo "sca: TRIVY_CACHE_DIR is not set (the vuln-db job sets it)" >&2
  exit 1
fi
db_dir=$cache_dir/db
if [ ! -d "$db_dir" ] || [ -z "$(ls "$db_dir" 2>/dev/null)" ]; then
  echo "sca: no vulnerability database in '$db_dir' (vuln-db must prefetch it first)" >&2
  exit 1
fi

# run_pass FORMAT OUTPUT [FLAGS...]: one trivy fs pass over the repository
# with the shared arguments, the given report format and output file.
run_pass() {
  _fmt=$1
  _out=$2
  shift 2
  # Word splitting is intended: the VEX pair arrives as two arguments.
  # shellcheck disable=SC2086
  trivy fs --scanners vuln \
    --ignorefile "$ignore" \
    --skip-dirs "$TRIVY_SKIP_DIRS" \
    --cache-dir "$cache_dir" --skip-db-update \
    $vex \
    "$@" \
    --format "$_fmt" --output "$_out" \
    .
}

# 1. The blocking verdict: Trivy applies the severity filter itself, so the
#    script never re-implements severity comparison.
rc=0
run_pass json "$tmp/verdict.json" \
  --severity "$TRIVY_BLOCKING_SEVERITY" --exit-code 1 || rc=$?
verdict=$(trivy_verdict "$rc" "sca: the verdict pass")
if [ "$verdict" = error ]; then
  exit "$rc"
fi

# 2. and 3. Full evidence with every severity, then the published artifact.
if ! run_pass json reports/trivy-sca.json; then
  echo "sca: the JSON report pass failed" >&2
  exit 1
fi
if ! run_pass sarif reports/trivy-sca.sarif; then
  echo "sca: the SARIF report pass failed" >&2
  exit 1
fi
trivy_require_report reports/trivy-sca.sarif "sca: the SCA SARIF report" || exit 1

if [ "$verdict" = blocking ]; then
  echo "sca: blocking dependency finding(s) at or above $TRIVY_BLOCKING_SEVERITY (see reports/trivy-sca.sarif)" >&2
  exit 1
fi
