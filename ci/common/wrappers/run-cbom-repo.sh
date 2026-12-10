#!/bin/sh
# cdxgen `cbom` execution wrapper (design D4): the merged trivial pair for
# the repository CBOM pass — no preparation job, no contract dotenv. The
# wrapper composes the argv itself: the checkout is the only scan target
# (the pass consumes nothing but the repository checkout, so the job needs
# no upstream), the output path and the spec version are pinned here (1.6 —
# CBOMkit-theia emits 1.6 only and the merge normalizes to 1.6). The tool's
# own non-zero exit is trustworthy and is the verdict; the wrapper adds the
# fresh-output check the image pass needs for theia's silent-failure mode:
# a missing or empty document fails closed, naming it. The provider YAML
# carries no flags, thresholds, or exit-code mapping; the wrapper carries no
# gate policy of its own.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
mkdir -p reports

if ! cbom -o reports/cbom.repo.cdx.json --spec-version 1.6 .; then
  echo "cbom-repo: the repository CBOM scan failed (cdxgen cbom exited non-zero)" >&2
  exit 1
fi

if [ ! -s reports/cbom.repo.cdx.json ] \
  || ! grep -q '[^[:space:]]' reports/cbom.repo.cdx.json; then
  echo "cbom-repo: the repository CBOM document was not written ('reports/cbom.repo.cdx.json' missing or empty)" >&2
  exit 1
fi

echo "cbom-repo: the repository CBOM is in reports/cbom.repo.cdx.json"
