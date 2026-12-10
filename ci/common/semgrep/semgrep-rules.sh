#!/bin/sh
# The Semgrep rule-set builder (design D1, D2): the revision resolution, the
# tarball fetch-extract, and the security filter live in the
# ci/common/gates/semgrep_rules.py module; this wrapper runs it on any python3 (the
# semgrep image in CI, the mise interpreter locally) — a real call site with
# a stdout contract, not a pass-through. Stdout is the filtered rules.json
# path, exit codes are the verdict, and progress goes to stderr — the
# ci/common/wrappers/run-sast.sh call site (rules=$(ci/common/semgrep/semgrep-rules.sh)) is unchanged.
set -eu
CI_DIR=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PYTHONPATH="$CI_DIR${PYTHONPATH:+:$PYTHONPATH}"
exec python3 -m gates.semgrep_rules
