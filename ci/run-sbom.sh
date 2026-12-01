#!/bin/sh
# Syft catalogue execution wrapper (design D1, D2): consumes the argv the
# preparation computed (SC_SBOM_ARGS) and holds no validation of its own —
# the target and the outputs are the preparation's; the provider YAML
# carries no flags, thresholds, or exit-code mapping of its own.
# One Syft catalogue pass over the staged digest — the only address (D5) —
# producing both CRA-recognised formats and the native Syft document (the
# catalogue the vex mode's matcher consumes, so the matcher never contacts
# the registry). The credentials reach Syft through its documented
# environment variables — plumbing, not validation. The verdict is Syft's
# exit code; the SBOM documents are validated by the consuming preparation.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
set -f                      # the argv carries glob tokens: no expansion.
# Word splitting is the point: the computed argv arrives as one string.
# shellcheck disable=SC2086
exec env \
  SYFT_REGISTRY_AUTH_AUTHORITY="$SC_REGISTRY" \
  SYFT_REGISTRY_AUTH_USERNAME="$CI_REGISTRY_USER" \
  SYFT_REGISTRY_AUTH_PASSWORD="$CI_REGISTRY_PASSWORD" \
  syft $SC_SBOM_ARGS
