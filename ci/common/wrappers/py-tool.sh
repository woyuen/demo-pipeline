#!/bin/sh
# Shared bootstrap for the Python dev tooling (design D7): ensures the project
# virtualenv holds the exact-pinned tooling from requirements.txt, creating it
# from python3 when missing, then runs the named tool with the remaining
# arguments from the repository root. The thin wrappers ci/lint-py.sh and
# ci/test-py.sh go through here, so local and CI bootstrap identically.
set -eu

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
VENV="$REPO_ROOT/.venv"
TOOL=${1:-}
if [ -z "$TOOL" ]; then
  echo "usage: ci/common/wrappers/py-tool.sh TOOL [ARGS...]" >&2
  exit 2
fi
shift

if [ ! -x "$VENV/bin/$TOOL" ]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --quiet -r "$REPO_ROOT/requirements.txt"
fi

cd "$REPO_ROOT"
exec "$VENV/bin/$TOOL" "$@"
