#!/bin/sh
# Trivy container-scan execution wrapper (design D1, D2, D4): consumes the
# per-pass argv the preparation computed (IMAGE_VERDICT_ARGS /
# IMAGE_JSON_ARGS / IMAGE_SARIF_ARGS) and holds no validation, no defaults,
# no policy of its own — the composed target, the severity filter, the
# database and the VEX input are the preparation's; the provider YAML
# carries no flags, thresholds, or exit-code mapping of its own.
# Scans the staged image **by digest**, as stored in the registry — never a
# rebuilt image and never a tag — with the prefetched vulnerability
# database, and never a database download. The image was staged by the build
# job, which recorded the digest the registry retained; scanning that digest
# is what makes the scanned image the built image. The registry credentials
# reach the scanner through its documented environment variables
# (TRIVY_USERNAME/TRIVY_PASSWORD) — never arguments, never logged, never a
# contract.
# The scan shares the SCA gate's verdict/evidence split (three passes over
# the image): the verdict pass (--severity-filtered, --exit-code 1, its
# stdout discarded), the full JSON pass (reports/trivy-image.json), the
# SARIF pass (reports/trivy-image.sarif, the published artifact).
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.

# run_pass [FLAGS...]: one trivy image pass with the credentials plumbed
# into the scanner's environment per call (the per-job pair, never logged).
run_pass() {
  # Word splitting is the point: each computed argv arrives as one string.
  # shellcheck disable=SC2086
  TRIVY_USERNAME="$CI_REGISTRY_USER" TRIVY_PASSWORD="$CI_REGISTRY_PASSWORD" \
    trivy "$@"
}

# 1. The blocking verdict: Trivy applies the severity filter itself, so the
#    wrapper never re-implements severity comparison.
rc=0
run_pass $IMAGE_VERDICT_ARGS >/dev/null || rc=$?
case $rc in
  0) verdict=clean ;;
  1) verdict=blocking ;;
  *)
    echo "trivy: container-scan: the verdict pass exited with code $rc (scan error)" >&2
    exit "$rc"
    ;;
esac

# 2. and 3. Full evidence with every severity, then the published artifact.
# shellcheck disable=SC2086
run_pass $IMAGE_JSON_ARGS
# shellcheck disable=SC2086
run_pass $IMAGE_SARIF_ARGS
if [ ! -s reports/trivy-image.sarif ]; then
  echo "trivy: container-scan: the image SARIF report was not written ('reports/trivy-image.sarif')" >&2
  exit 1
fi

if [ "$verdict" = blocking ]; then
  echo "container-scan: blocking image finding(s) at or above the configured severity (see reports/trivy-image.sarif)" >&2
  exit 1
fi
