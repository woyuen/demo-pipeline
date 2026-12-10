#!/bin/sh
# Prints the diff-scan baseline commit id to inject as BASELINE_COMMIT into
# the sast and secrets gates' preparations (ci/gates/sast.py,
# ci/gates/secrets.py — the gates only check the variable's existence). Pipelines get the baseline nearly free from the platform — on
# GitLab MR pipelines CI_MERGE_REQUEST_DIFF_BASE_SHA is used verbatim — but
# local clones provide nothing, hence this script: the merge-base of the
# trunk and HEAD, which covers every layout:
#   - working on the trunk (the only branch): what is already pushed;
#   - feature branch whose remote was never pushed: the same trunk
#     merge-base (the missing remote branch is irrelevant);
#   - feature branch whose remote is pushed: the same trunk merge-base, so
#     every push re-covers the branch's changes deterministically.
# When the trunk ref cannot be resolved (repository without a remote yet,
# shallow CI checkout without enough history), prints nothing: the gates then
# scan everything instead of aborting.
# Trunk ref: $1, else $BASELINE_TRUNK_REF, else origin/main.
set -eu

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)

if [ -n "${CI_MERGE_REQUEST_DIFF_BASE_SHA:-}" ]; then
  printf '%s\n' "$CI_MERGE_REQUEST_DIFF_BASE_SHA"
  exit 0
fi

trunk=${1:-${BASELINE_TRUNK_REF:-origin/main}}
if base=$(git -C "$REPO_ROOT" merge-base "$trunk" HEAD 2>/dev/null); then
  printf '%s\n' "$base"
else
  echo "baseline: no usable trunk ref '$trunk' (scanning everything)" >&2
fi
exit 0
