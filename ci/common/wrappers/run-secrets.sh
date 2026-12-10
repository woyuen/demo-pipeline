#!/bin/sh
# Kingfisher execution wrapper (design D1, D2): consumes the argv the
# preparation computed (SECRETS_SCAN_ARGS) and holds no validation of its
# own — the scope file, the baseline format, the staged/baseline conflict
# and every flag are the preparation's; the provider YAML carries no flags,
# thresholds, or exit-code mapping of its own.
# One Kingfisher scan, live validation disabled (no outbound call, offline by
# construction). The scanner's exit code is the verdict (0 clean, 200
# findings, anything else a scan error); SECRETS_BLOCKING=false (the
# contract) records findings without failing — but a scan error, or a
# findings exit whose report went missing, fails closed in every mode.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.
# Word splitting is the point: the computed argv arrives as one string.
# shellcheck disable=SC2086
set -- $SECRETS_SCAN_ARGS
rc=0
kingfisher "$@" || rc=$?
if [ "$rc" -eq 200 ] && [ "$SECRETS_BLOCKING" = false ] && [ -s reports/kingfisher.sarif ]; then
  exit 0
fi
[ "$rc" -eq 0 ] || exit "$rc"
[ -s reports/kingfisher.sarif ] || {
  echo "secrets: kingfisher wrote no report" >&2
  exit 1
}
