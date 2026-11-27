#!/bin/sh
# Container scan gate (design D1, D3): scans the staged image **by digest**,
# as stored in the registry — never a rebuilt image and never a tag — with
# the prefetched vulnerability database, and never a database download. The
# image was staged by ci/docker-build.sh, which recorded the digest the
# registry retained; scanning that digest is what makes the scanned image the
# built image.
# The scan shares the SCA gate's verdict/evidence split (three passes over
# the image, all with the committed ignore file, the VEX input and the
# prefetched database):
#   1. the verdict pass — a --severity-filtered run with --exit-code 1 whose
#      exit code is the blocking verdict (0 clean, 1 a finding at or above
#      the threshold, anything else a scan error that blocks in every mode);
#   2. the full JSON pass — every severity, reports/trivy-image.json (log
#      evidence);
#   3. the SARIF pass — every severity, reports/trivy-image.sarif (the
#      published artifact).
# Inputs:
#   IMAGE_DIGEST             required: the digest the build job recorded
#                            (reports/image.env, a dotenv artifact)
#   CI_REGISTRY_IMAGE        required: the registry image path to scan
#   CI_REGISTRY_USER         required: the per-job ephemeral registry user,
#                            passed to the scanner as TRIVY_USERNAME
#   CI_REGISTRY_PASSWORD     required: the per-job ephemeral registry
#                            password, passed to the scanner as
#                            TRIVY_PASSWORD — never an argument, never logged
#   TRIVY_CACHE_DIR          required: the prefetched vulnerability database
#                            (the vuln-db job); never downloaded here
#                            (--skip-db-update); missing database fails closed
#   VEX_FILE                 optional: a VEX file whose statements justify
#                            findings (--vex); set but unreadable fails closed
# .trivyignore at the repository root is passed explicitly to every pass and
# must exist; an empty file is valid (nothing ignored).
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
. ./ci/lib.sh

ignore=$(trivy_ignore_file) || exit 1
vex=$(trivy_vex_args) || exit 1

digest=${IMAGE_DIGEST:-}
if [ -z "$digest" ]; then
  echo "container-scan: IMAGE_DIGEST is not set (the docker-build job records it)" >&2
  exit 1
fi
image_path=${CI_REGISTRY_IMAGE:-}
if [ -z "$image_path" ]; then
  echo "container-scan: CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)" >&2
  exit 1
fi
registry_user=${CI_REGISTRY_USER:-}
if [ -z "$registry_user" ]; then
  echo "container-scan: CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)" >&2
  exit 1
fi
registry_password=${CI_REGISTRY_PASSWORD:-}
if [ -z "$registry_password" ]; then
  echo "container-scan: CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)" >&2
  exit 1
fi

cache_dir=${TRIVY_CACHE_DIR:-}
if [ -z "$cache_dir" ]; then
  echo "container-scan: TRIVY_CACHE_DIR is not set (the vuln-db job sets it)" >&2
  exit 1
fi
db_dir=$cache_dir/db
if [ ! -d "$db_dir" ] || [ -z "$(ls "$db_dir" 2>/dev/null)" ]; then
  echo "container-scan: no vulnerability database in '$db_dir' (vuln-db must prefetch it first)" >&2
  exit 1
fi

target="$image_path@$digest"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# run_pass FORMAT OUTPUT [FLAGS...]: one trivy image pass over the staged
# digest with the shared arguments, the given report format and output file.
run_pass() {
  _fmt=$1
  _out=$2
  shift 2
  # Word splitting is intended: the VEX pair arrives as two arguments.
  # shellcheck disable=SC2086
  TRIVY_USERNAME="$registry_user" TRIVY_PASSWORD="$registry_password" \
    trivy image "$target" \
    --scanners vuln \
    --ignorefile "$ignore" \
    --cache-dir "$cache_dir" --skip-db-update \
    $vex \
    "$@" \
    --format "$_fmt" --output "$_out"
}

# 1. The blocking verdict: Trivy applies the severity filter itself, so the
#    script never re-implements severity comparison.
rc=0
run_pass json "$tmp/verdict.json" \
  --severity "$TRIVY_BLOCKING_SEVERITY" --exit-code 1 || rc=$?
verdict=$(trivy_verdict "$rc" "container-scan: the verdict pass")
if [ "$verdict" = error ]; then
  exit "$rc"
fi

# 2. and 3. Full evidence with every severity, then the published artifact.
if ! run_pass json reports/trivy-image.json; then
  echo "container-scan: the JSON report pass failed" >&2
  exit 1
fi
if ! run_pass sarif reports/trivy-image.sarif; then
  echo "container-scan: the SARIF report pass failed" >&2
  exit 1
fi
trivy_require_report reports/trivy-image.sarif "container-scan: the image SARIF report" || exit 1

if [ "$verdict" = blocking ]; then
  echo "container-scan: blocking image finding(s) at or above $TRIVY_BLOCKING_SEVERITY (see reports/trivy-image.sarif)" >&2
  exit 1
fi
