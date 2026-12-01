#!/bin/sh
# Grype matcher execution wrapper (design D1, D2): consumes the argv the
# preparation computed (SC_VEX_ARGS) and holds no validation of its own —
# the catalogue, the committed VEX pair and the outputs are the
# preparation's; the provider YAML carries no flags, thresholds, or
# exit-code mapping of its own.
# The matcher consumes the catalogue the sbom mode produced from the staged
# digest (validated by the preparation to name the recorded digest) — never
# the registry, never a download. Updates are disabled and the database
# comes from the grype-db job's prefetched cache, which reaches the matcher
# unchanged through GRYPE_DB_CACHE_DIR (environment plumbing, not
# validation). The pass carries no severity threshold of its own: it
# produces evidence, the CRITICAL/HIGH verdict stays with the container
# scan, and the divergence cross-check is the sign preparation's (design
# D10). Grype applies OpenVEX but has no OpenVEX output format (measured on
# 0.122.1), so the published OpenVEX is the committed document itself,
# published after the matcher succeeded — no conversion happens.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.
# Word splitting is the point: the computed argv arrives as one string.
# shellcheck disable=SC2086
if ! GRYPE_DB_AUTO_UPDATE=false grype $SC_VEX_ARGS; then
  echo "supply-chain: the Grype matcher pass failed" >&2
  exit 1
fi

# The published OpenVEX is the committed document itself, byte for byte.
cp "$SC_VEX_FILE" reports/vex.openvex.json
