#!/bin/sh
# Vulnerability-database prefetch (design D3): makes Trivy's vulnerability
# database available to the SCA gate, so no scan ever downloads one itself.
# The database is downloaded into $TRIVY_CACHE_DIR only when the cache holds
# no stamp or the stamp is older than 18 hours; a successful download writes
# the stamp (.trivy-db-fetched, epoch seconds) beside the database. A failed
# download leaves no stamp and fails the job, so the next run retries.
# The 18-hour window is evaluated with the `date` command found on PATH,
# which keeps the window hermetically testable.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"

cache_dir=${TRIVY_CACHE_DIR:-}
if [ -z "$cache_dir" ]; then
  echo "vuln-db: TRIVY_CACHE_DIR is not set" >&2
  exit 1
fi
if ! command -v trivy >/dev/null 2>&1; then
  echo "vuln-db: command 'trivy' is not available" >&2
  exit 1
fi

stamp=$cache_dir/.trivy-db-fetched
max_age=64800  # 18 hours, in seconds: a daily pipeline downloads once.

mkdir -p "$cache_dir"
now=$(date +%s)
fetched=0
if [ -f "$stamp" ]; then
  fetched=$(cat "$stamp" 2>/dev/null || true)
  case $fetched in
    '' | *[!0-9]*) fetched=0 ;;  # a corrupt stamp is as good as none
  esac
fi
age=$((now - fetched))
if [ "$age" -lt "$max_age" ]; then
  echo "vuln-db: cached vulnerability database is fresh (age ${age}s < 18h); no download"
  exit 0
fi

if ! trivy image --download-db-only --cache-dir "$cache_dir"; then
  echo "vuln-db: downloading the vulnerability database failed" >&2
  exit 1
fi
date +%s >"$stamp"
echo "vuln-db: vulnerability database refreshed in $cache_dir"
