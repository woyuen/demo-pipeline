#!/bin/sh
# Transient pruning execution wrapper (prune-transient-artifacts design
# D3, amended by the single-run adapter): a POSIX-sh member of the
# run-*.sh family, run by the caller's prune-transients job on a green
# conclusion — both units complete successfully. It deletes exactly
# the run's artifacts whose names the committed classification
# (ci/common/transient-artifacts.list) calls transient — no other name, no other
# run — and leaves the evidence artifacts untouched. On a failed run the
# job is skipped: the handoffs stay for the one-day retention, so a
# partial re-run of that run still finds its producers' artifacts. A
# failed prune is visible on the job's step and never alters the run's
# recorded conclusion (the step carries continue-on-error: a fork's
# read-only token cannot delete, and there the one-day retention remains
# the residency bound — the prune is storage hygiene, never a gate).
# The client is the hosted runner's own `gh` CLI (a tracking dependency,
# the PyYAML apk precedent: runner-provided, not digest-pinnable), listing
# and deleting through the Actions REST API with the token in the
# environment only (GH_TOKEN; never an argument, never a header composed
# by hand). One listing call: the pipeline publishes ~20 artifacts per
# run, far under the page size, and the run-scoped endpoint addresses
# this run's artifacts alone.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)"

# Fail-closed guards: every input is validated here, naming what is
# missing, before anything is listed or deleted.
: "${WORKFLOW_RUN_ID:?WORKFLOW_RUN_ID is not set (the job passes github.run_id)}"
: "${GITHUB_API_URL:?GITHUB_API_URL is not set (the runner provides the API base)}"
: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is not set (the runner provides the owner/repo pair)}"
: "${GH_TOKEN:?GH_TOKEN is not set (the workflow passes github.token)}"
TRANSIENT_ARTIFACTS_LIST="${TRANSIENT_ARTIFACTS_LIST:-}"
if [ -z "$TRANSIENT_ARTIFACTS_LIST" ]; then
  echo "prune: TRANSIENT_ARTIFACTS_LIST is not set (the workflow passes ci/common/transient-artifacts.list)" >&2
  exit 1
fi
if [ ! -r "$TRANSIENT_ARTIFACTS_LIST" ]; then
  echo "prune: the classification file TRANSIENT_ARTIFACTS_LIST ('$TRANSIENT_ARTIFACTS_LIST') is missing or unreadable" >&2
  exit 1
fi
if ! command -v gh >/dev/null 2>&1; then
  echo "prune: the gh client is not on PATH (the hosted runner provides it)" >&2
  exit 1
fi

# The committed classification is the only deletion list: the first
# column of every transient line (the GitHub upload name; `-` names no
# upload), blank lines and comments skipped.
names=$(awk \
  '!/^#/ && NF >= 3 && $1 != "-" && $3 == "transient" { printf "%s ", $1 }' \
  "$TRANSIENT_ARTIFACTS_LIST")

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
listing="$tmp/artifacts"

if ! gh api \
  "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/runs/$WORKFLOW_RUN_ID/artifacts?per_page=100" \
  --jq '.artifacts[] | "\(.id) \(.name)"' >"$listing"; then
  echo "prune: listing the artifacts of run $WORKFLOW_RUN_ID failed" >&2
  exit 1
fi

while read -r id name; do
  [ -n "$id" ] || continue
  case " $names " in
    *" $name "*)
      if ! gh api -X DELETE \
        "$GITHUB_API_URL/repos/$GITHUB_REPOSITORY/actions/artifacts/$id" \
        >/dev/null; then
        echo "prune: deleting artifact '$name' ($id) failed" >&2
        exit 1
      fi
      echo "prune: deleted transient artifact '$name' ($id)"
      ;;
  esac
done <"$listing"

echo "prune: run $WORKFLOW_RUN_ID pruned"
