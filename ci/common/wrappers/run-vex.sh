#!/bin/sh
# Grype matcher execution wrapper (design D1, D2, D3): consumes the argv the
# preparation computed (SC_VEX_ARGS) and holds no validation of its own —
# the catalogue, the committed VEX pair, the threshold and the outputs are
# the preparation's; the provider YAML carries no flags, thresholds, or
# exit-code mapping of its own.
# The matcher consumes the catalogue the sbom mode produced from the staged
# digest (validated by the preparation to name the recorded digest) — never
# the registry, never a download. Updates are disabled and the database
# comes from the grype-db job's prefetched cache, which reaches the matcher
# unchanged through GRYPE_DB_CACHE_DIR (environment plumbing, not
# validation). The pass carries the image blocking verdict: measured on the
# pinned Grype 0.122.1, `--fail-on` exits 2 on a finding at or above the
# threshold, 0 otherwise, 1 on a scan error; the wrapper maps 0 → clean,
# 2 → blocking (exit 1, naming reports/grype.sarif), anything else → a scan
# error that blocks in every mode. The single invocation writes the complete
# evidence before the blocking exit (measured, see ci/common/wrappers/run-sca.sh fact (a)),
# and the verbatim OpenVEX publication is the committed document itself —
# published beside the reports whenever the scan produced a verdict, not
# published when the scan errored (nothing was adjudicated). Grype applies
# OpenVEX but has no OpenVEX output format (measured on 0.122.1), so no
# conversion happens.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
mkdir -p reports
set -f
# Word splitting is the point: the computed argv arrives as one string.
# shellcheck disable=SC2086
rc=0
GRYPE_DB_AUTO_UPDATE=false grype $SC_VEX_ARGS || rc=$?
case $rc in
  0) : ;;
  2) verdict=blocking ;;
  *)
    echo "grype: supply-chain: the matcher pass exited with code $rc (scan error)" >&2
    exit "$rc"
    ;;
esac

# The reports prove what the matcher saw, in every verdict mode; a run that
# leaves none of them did not scan (fail closed, naming the report).
for report in reports/grype.json reports/grype.cdx.json reports/grype.sarif; do
  if [ ! -s "$report" ]; then
    echo "grype: supply-chain: the matcher report was not written ('$report')" >&2
    exit 1
  fi
done

# The published OpenVEX is the committed document itself, byte for byte —
# the statements in force for this build, beside the scan record.
cp "$SC_VEX_FILE" reports/vex.openvex.json

if [ "${verdict:-}" = blocking ]; then
  echo "supply-chain: blocking image finding(s) at or above the configured severity (see reports/grype.sarif)" >&2
  exit 1
fi
