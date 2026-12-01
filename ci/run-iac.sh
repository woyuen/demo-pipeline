#!/bin/sh
# Trivy IaC execution wrapper (design D1, D2, D4): consumes the per-pass
# argv the preparation computed (IAC_VERDICT_ARGS / IAC_JSON_ARGS /
# IAC_SARIF_ARGS) and holds no validation, no defaults, no policy of its own
# — the severity filter, the skip files and directories, the ignore file
# and the VEX input are the preparation's; the provider YAML carries no
# flags, thresholds, or exit-code mapping of its own.
# One Trivy configuration scan of the build and deployment configuration
# shipped with the build — the container build definition, the pipeline
# definitions and the SQL migration files — in the same three passes as the
# SCA gate:
#   1. the verdict pass — a --severity-filtered run with --exit-code 1 whose
#      exit code is the blocking verdict (0 clean, 1 a finding at or above
#      the threshold, anything else a scan error that blocks in every mode);
#      its stdout is discarded;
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
# and the full JSON pass stay separate (as in ci/run-sca.sh).
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.

# 1. The blocking verdict: Trivy applies the severity filter itself, so the
#    wrapper never re-implements severity comparison.
# Word splitting is the point: each computed argv arrives as one string.
# shellcheck disable=SC2086
rc=0
trivy $IAC_VERDICT_ARGS >/dev/null || rc=$?
case $rc in
  0) verdict=clean ;;
  1) verdict=blocking ;;
  *)
    echo "trivy: iac: the verdict pass exited with code $rc (scan error)" >&2
    exit "$rc"
    ;;
esac

# 2. and 3. Full evidence with every severity, then the published artifact.
# shellcheck disable=SC2086
trivy $IAC_JSON_ARGS
# shellcheck disable=SC2086
trivy $IAC_SARIF_ARGS
if [ ! -s reports/trivy-iac.sarif ]; then
  echo "trivy: iac: the IaC SARIF report was not written ('reports/trivy-iac.sarif')" >&2
  exit 1
fi

if [ "$verdict" = blocking ]; then
  echo "iac: blocking configuration finding(s) at or above the configured severity (see reports/trivy-iac.sarif)" >&2
  exit 1
fi
