#!/bin/sh
# The gate-logic test suite (design D7): pytest over test/gates, hermetic by
# project rule. Locally the pnpm script test:py and the CI gate-logic job run
# this wrapper; the tooling itself lives in the project virtualenv that
# ci/py-tool.sh bootstraps.
exec "$(dirname -- "$0")/py-tool.sh" pytest test/gates
