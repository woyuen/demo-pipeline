#!/bin/sh
# The gate-logic test suite (design D7): pytest over the gate package's
# tests (ci/common/gates/tests, the suite's home beside the modules it
# tests), hermetic by project rule. Locally the pnpm script test:py and the
# CI gate-logic job run this wrapper; the tooling itself lives in the
# project virtualenv that ci/py-tool.sh bootstraps.
exec "$(dirname -- "$0")/py-tool.sh" pytest ci/common/gates/tests
