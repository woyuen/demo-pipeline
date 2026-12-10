#!/bin/sh
# Grype vulnerability-database prefetch (design D6): makes Grype's
# vulnerability database available to the supply-chain gate, so the matcher
# never downloads one itself. The database is downloaded into
# $GRYPE_DB_CACHE_DIR only when the cache holds no stamp or the stamp is
# older than 24 hours; a successful download writes the stamp
# (.grype-db-fetched, epoch seconds) beside the database. A failed download
# leaves no stamp and fails the job, so the next run retries.
# The job applies no severity threshold of its own: it only makes the
# database available.
# The 24-hour window is evaluated with the `date` command found on PATH,
# which keeps the window hermetically testable. Grype reads its cache
# location from the same GRYPE_DB_CACHE_DIR variable, so the download is the
# bare `grype db update`.
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"

cache_dir=${GRYPE_DB_CACHE_DIR:-}
if [ -z "$cache_dir" ]; then
  echo "grype-db: GRYPE_DB_CACHE_DIR is not set" >&2
  exit 1
fi
if ! command -v grype >/dev/null 2>&1; then
  echo "grype-db: command 'grype' is not available" >&2
  exit 1
fi

stamp=$cache_dir/.grype-db-fetched
max_age=86400  # 24 hours, in seconds: a daily pipeline downloads once.

# The verified fact travels as a dotenv contract (design D2 of the
# degrease change): written by this script, beside the verification that
# already fails the job, so the consuming preparations validate the
# contract instead of the database bytes. Single-line KEY=VALUE data, never
# secret; a prefetch that produced no database publishes no contract.
publish_contract() {
  mkdir -p reports
  printf 'GRYPE_DB_OK=true\n' >reports/grype-db-ok.env
}

mkdir -p "$cache_dir"
now=$(date +%s)
fetched=0
# The database-presence probe (design D4 of the degrease change): one local
# function for the check both paths shared. A stamp is not a database. The
# cache transports are best-effort: a directory holding the stamp alone (a
# partial restore, or a save a failed consumer job's post-step still wrote
# — measured on GitHub Actions, 2026-12-04) must not pass as fresh, or the
# gate consumes an empty cache while the prefetch reports success. A cache
# directory with no file besides the stamp is therefore as good as no stamp.
db_present() {
  for entry in "$cache_dir"/*; do
    if [ -e "$entry" ]; then
      return 0
    fi
  done
  return 1
}
if [ -f "$stamp" ] && db_present; then
  fetched=$(cat "$stamp" 2>/dev/null || true)
  case $fetched in
    '' | *[!0-9]*) fetched=0 ;;  # a corrupt stamp is as good as none
  esac
fi
age=$((now - fetched))
if [ "$age" -lt "$max_age" ]; then
  echo "grype-db: cached vulnerability database is fresh (age ${age}s < 24h); no download"
  publish_contract
  exit 0
fi

if ! grype db update; then
  echo "grype-db: downloading the vulnerability database failed" >&2
  exit 1
fi
# A zero exit is not a database. Measured (GitHub Actions, 2026-12-04): the
# update can report success without leaving one — its 'no update available'
# path writes nothing — and the wrapper that trusted the exit code wrote the
# stamp and reported success on an empty cache. Exit 0 must mean the
# database is in the cache dir: verified here, before the stamp, fail-closed
# naming the empty cache.
if ! db_present; then
  echo "grype-db: the update exited 0 but left no database in '$cache_dir'" >&2
  exit 1
fi
date +%s >"$stamp"
publish_contract
echo "grype-db: vulnerability database refreshed in $cache_dir"
