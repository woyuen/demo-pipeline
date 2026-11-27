#!/bin/sh
# IaC gate (design D1, D2, D4, D5, D6): one Trivy configuration scan of the
# build and deployment configuration shipped with the build — the container
# build definition, the pipeline definitions and the SQL migration files —
# in the same three passes as the SCA gate:
#   1. the verdict pass — a --severity-filtered run with --exit-code 1 whose
#      exit code is the blocking verdict (0 clean, 1 a finding at or above
#      the threshold, anything else a scan error that blocks in every mode);
#   2. the full JSON pass — every severity, reports/trivy-iac.json (log
#      evidence);
#   3. the SARIF pass — every severity, reports/trivy-iac.sarif (the
#      published artifact).
# `trivy config` scans for misconfigurations only (its bundled checks cover
# the Dockerfile, Kubernetes, Terraform, CloudFormation and Ansible formats),
# so this gate needs no vulnerability database and declares no cache. The
# `--scanners misconfig` flag named in earlier plans is rejected by the
# pinned 0.76.2 binary (unknown flag): the subcommand already is the
# misconfiguration mode. The pinned image ships no jq, so the verdict pass
# and the full JSON pass stay separate (as in ci/sca.sh).
# Documentation (*.md) is excluded with --skip-files, matching the SAST
# exclusion rationale: prose produces false positives.
# Inputs:
#   TRIVY_BLOCKING_SEVERITY  optional: severities that block (default
#                            CRITICAL,HIGH, shared with the SCA gate).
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

# run_pass FORMAT OUTPUT [FLAGS...]: one trivy config pass over the
# repository with the shared arguments, the given report format and output
# file.
run_pass() {
  _fmt=$1
  _out=$2
  shift 2
  # Word splitting is intended: the VEX pair arrives as two arguments.
  # shellcheck disable=SC2086
  trivy config \
    --skip-files '*.md' \
    --skip-dirs "$TRIVY_SKIP_DIRS" \
    --ignorefile "$ignore" \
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
verdict=$(trivy_verdict "$rc" "iac: the verdict pass")
if [ "$verdict" = error ]; then
  exit "$rc"
fi

# 2. and 3. Full evidence with every severity, then the published artifact.
if ! run_pass json reports/trivy-iac.json; then
  echo "iac: the JSON report pass failed" >&2
  exit 1
fi
if ! run_pass sarif reports/trivy-iac.sarif; then
  echo "iac: the SARIF report pass failed" >&2
  exit 1
fi
trivy_require_report reports/trivy-iac.sarif "iac: the IaC SARIF report" || exit 1

if [ "$verdict" = blocking ]; then
  echo "iac: blocking configuration finding(s) at or above $TRIVY_BLOCKING_SEVERITY (see reports/trivy-iac.sarif)" >&2
  exit 1
fi
