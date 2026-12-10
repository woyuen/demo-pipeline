#!/bin/sh
# cyclonedx-cli validate execution wrapper (design D5): the preparation
# (`gates.supply_chain cbom`) validated both input documents, merged them
# (the stdlib component union — cyclonedx-cli's merge is measured to
# produce schema-invalid documents from valid inputs), and published the
# merged document through its artifacts; this wrapper holds no validation
# of its own — it word-splits exactly the contract's validation argv (with
# `set -f`, since argv values carry glob tokens), runs the validate whose
# exit code is the chain's schema verdict, and guards its own output (a
# missing or empty merged document fails closed). The provider YAML
# carries no flags, thresholds, or exit-code mapping; the wrapper carries
# no gate policy of its own.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"

: "${CBOM_VALIDATE_ARGS:?CBOM_VALIDATE_ARGS is not set (the cbom preparation writes the contract)}"

set -f

if ! cyclonedx validate $CBOM_VALIDATE_ARGS; then
  echo "cbom-merge: validating the merged CBOM failed (the schema verdict)" >&2
  exit 1
fi

if [ ! -s reports/cbom.cdx.json ] \
  || ! grep -q '[^[:space:]]' reports/cbom.cdx.json; then
  echo "cbom-merge: the merged CBOM document was not written ('reports/cbom.cdx.json' missing or empty)" >&2
  exit 1
fi

echo "cbom-merge: the validated merged CBOM is in reports/cbom.cdx.json"
