#!/bin/sh
# Trivy SCA execution wrapper (design D1, D2, D4): consumes the per-pass
# argv the preparation computed (SCA_VERDICT_ARGS / SCA_JSON_ARGS /
# SCA_SARIF_ARGS) and holds no validation, no defaults, no policy of its own
# — the severity filter, the skip directories, the database and the VEX
# input are the preparation's; the provider YAML carries no flags,
# thresholds, or exit-code mapping of its own.
# One Trivy filesystem scan of the dependency graph declared by the committed
# lockfile and manifest, in three passes:
#   1. the verdict pass — a --severity-filtered run with --exit-code 1 whose
#      exit code is the blocking verdict (0 clean, 1 a finding at or above
#      the threshold, anything else a scan error that blocks in every mode);
#      its stdout is discarded;
#   2. the full JSON pass — every severity, reports/trivy-sca.json (log
#      evidence);
#   3. the SARIF pass — every severity, reports/trivy-sca.sarif (the
#      published artifact).
# The pinned aquasec/trivy image ships no jq (verified against 0.76.2), so
# the blocking verdict cannot be read back out of the full JSON without a
# hand-rolled parser: the verdict pass and the full JSON pass stay separate.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.

# 1. The blocking verdict: Trivy applies the severity filter itself, so the
#    wrapper never re-implements severity comparison.
# Word splitting is the point: each computed argv arrives as one string.
# shellcheck disable=SC2086
rc=0
trivy $SCA_VERDICT_ARGS >/dev/null || rc=$?
case $rc in
  0) verdict=clean ;;
  1) verdict=blocking ;;
  *)
    echo "trivy: sca: the verdict pass exited with code $rc (scan error)" >&2
    exit "$rc"
    ;;
esac

# 2. and 3. Full evidence with every severity, then the published artifact.
# shellcheck disable=SC2086
trivy $SCA_JSON_ARGS
# shellcheck disable=SC2086
trivy $SCA_SARIF_ARGS
if [ ! -s reports/trivy-sca.sarif ]; then
  echo "trivy: sca: the SCA SARIF report was not written ('reports/trivy-sca.sarif')" >&2
  exit 1
fi

if [ "$verdict" = blocking ]; then
  echo "sca: blocking dependency finding(s) at or above the configured severity (see reports/trivy-sca.sarif)" >&2
  exit 1
fi
