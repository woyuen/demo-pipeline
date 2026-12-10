#!/bin/sh
# Semgrep execution wrapper (design D1, D2): consumes the argv the
# preparation computed (SAST_SCAN_ARGS) and holds no validation of its own
# — the blocking flag, the baseline and the scan targets are the
# preparation's; the provider YAML carries no flags, thresholds, or
# exit-code mapping of its own.
# The rule set is built where the tool runs: ci/common/semgrep/semgrep-rules.sh needs
# curl/tar/sha256sum and python3+PyYAML (all present in the semgrep image
# and the local mise environment); git was only ever the baseline script's
# need, and it no longer runs in this job.
# Verdict: semgrep's exit code — 0 clean, 1 blocking findings, >=2 error.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
mkdir -p reports
rules=$(ci/common/semgrep/semgrep-rules.sh) || {
  echo "sast: cannot build the rule set (ci/common/semgrep/semgrep-rules.sh failed)" >&2
  exit 1
}
if [ -z "$rules" ] || [ ! -s "$rules" ]; then
  echo "sast: rule set is missing or empty ('$rules')" >&2
  exit 1
fi
set -f                      # the argv carries glob tokens: no expansion.
# Word splitting is the point: the computed argv arrives as one string.
# shellcheck disable=SC2086
exec semgrep --config "$rules" $SAST_SCAN_ARGS
