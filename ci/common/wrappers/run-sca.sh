#!/bin/sh
# SCA execution wrapper (design D1, D2, D4): consumes the per-pass argv the
# preparation computed (SCA_VERDICT_ARGS / SCA_SARIF_ARGS) and holds no
# validation, no defaults, no policy of its own — the blocking severity, the
# skip directories, the database and the VEX input are the preparation's; the
# provider YAML carries no flags, thresholds, or exit-code mapping of its own.
# One Grype invocation of the repository source (the committed dependency
# graph) carries both the verdict and the evidence: the blocking severity,
# the VEX input, and both output paths are the preparation's argv; the
# wrapper maps the exit codes — 0 clean, 2 a finding at or above the
# threshold, anything else a scan error that blocks in every mode.
# Measured facts, Grype 0.122.1 with a locally prefetched grype-db
# (GRYPE_DB_AUTO_UPDATE=false) and a throwaway source target:
#   (a) One invocation writes both outputs before the blocking exit:
#       `grype dir:<path> --fail-on high -o json=<path> -o sarif=<path>`
#       writes the complete json and sarif files and then exits 2 on a
#       blocking finding, 0 otherwise, 1 on a scan error (bad target, bad
#       flag value, missing VEX file). NOTE: this holds for the per-output
#       `-o FORMAT=PATH` form; the separate `--file` flag is honored only
#       once per invocation — two `--file` values write the last output's
#       file and silently drop the earlier one — so the argv never uses
#       `--file`. No D2 fallback (two-pass split) is taken.
#   (b) A finding suppressed by a committed not_affected OpenVEX statement
#       leaves the match set (--vex): the pass exits 0 and the finding is
#       recorded in the report's ignored_matches, outside the blocking set.
#   (c) The default directory cataloger reads pnpm-lock.yaml and
#       requirements.txt but NOT package.json (the javascript package
#       cataloger is image-scoped in syft 1.57.2); the preparation adds it
#       with `--select-catalogers +javascript-package-cataloger`, after which
#       all three files are catalogued.
#   (d) A failed scan can leave a zero-byte report file behind, so the
#       report check is a non-empty check (-s), not an existence check.
#   (e) db.auto-update defaults to true: the wrapper must run with
#       GRYPE_DB_AUTO_UPDATE=false — a gate never downloads a database; the
#       grype-db prefetch job owns the database.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.

# One invocation carries the verdict and the evidence: grype applies the
# severity filter itself, so the wrapper never re-implements severity
# comparison. The cataloger selection and the disabled auto-update are the
# measured policy values of fact (c)/(e): environment plumbing, not argv.
# Word splitting is the point: the computed argv arrives as one string.
# shellcheck disable=SC2086
rc=0
SYFT_SELECT_CATALOGERS="$SCA_SELECT_CATALOGERS" GRYPE_DB_AUTO_UPDATE=false \
  grype $SCA_ARGS || rc=$?
case $rc in
  0) : ;;
  2) verdict=blocking ;;
  *)
    echo "grype: sca: the scan exited with code $rc (scan error)" >&2
    exit "$rc"
    ;;
esac

# The reports are the evidence of what the scan saw, in every mode: a
# blocking run that leaves no report fails closed (fact (d) makes this a
# non-empty check).
if [ ! -s reports/grype-sca.sarif ]; then
  echo "grype: sca: the SCA SARIF report was not written ('reports/grype-sca.sarif')" >&2
  exit 1
fi
if [ ! -s reports/grype-sca.json ]; then
  echo "grype: sca: the SCA JSON report was not written ('reports/grype-sca.json')" >&2
  exit 1
fi

if [ "${verdict:-}" = blocking ]; then
  echo "sca: blocking dependency finding(s) at or above the configured severity (see reports/grype-sca.sarif)" >&2
  exit 1
fi
