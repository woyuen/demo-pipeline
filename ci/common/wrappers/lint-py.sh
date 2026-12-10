#!/bin/sh
# Ruff over the Python gate code (design D7): the gate package and its tests.
# Locally the pnpm script lint:py (wired into the lefthook hooks) and the CI
# gate-logic job run this wrapper; the tooling itself lives in the project
# virtualenv that ci/py-tool.sh bootstraps.
exec "$(dirname -- "$0")/py-tool.sh" ruff check --cache-dir ci/cache/ruff ci/common/gates
