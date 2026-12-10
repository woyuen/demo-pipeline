#!/bin/sh
# Cosign execution driver (design D2, D4, D6): a slim single-job command
# sequence plus key hygiene. The documented exception to the
# wrapper-holds-no-validation rule's uniform shape: the ephemeral key must
# never cross a job boundary, so the sequence stays in one job — but the
# driver holds no INPUT validation of its own (the preparation validates
# the contract values and the credentials; a missing tool fails closed at
# the first cosign call). Every value comes from the preparation's contract
# or the job environment, always quoted; the provider YAML carries no
# flags, thresholds, or exit-code mapping of its own.
# The ephemeral key pair is generated into the job's temporary directory
# (removed by the trap): the password protecting the private key reaches
# Cosign only through COSIGN_PASSWORD for the signing steps — never as an
# argument, never in a log line — and the private key itself is never
# published. Only the public key is (reports/cosign.pub).
# One signed in-toto attestation per document (four) plus the verification
# key's own (a fifth, self-signed): attached to the
# digest; the published bundle is the attached attestation itself, fetched
# by predicate type right after attachment — the evidence under reports/ is
# what the registry holds, never a second signing pass (cosign 2.6.5
# measured: no local bundle flag). A failed attachment or fetch stops the
# driver before any later one. The registry credentials reach login through
# the job environment (the password on standard input) and nowhere else.
# Offline verification with the published public key: no OIDC identity
# claims and no transparency log are involved. The verifier's transcript
# (the checks and the payload dump) is discarded: the verdict is the exit
# code and the job log carries no payload dump, while standard error is
# untouched so a failure still names its cause.
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)"
mkdir -p reports

# The verification key's attestation type (the fetch identity; the GitLab
# registry's media-type allowlist rejected the regctl artifact route — the
# cosign attest path is the proven one on both registries).
KEY_TYPE="application/vnd.demo-pipeline.cosign.pub"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Login without a username stores an auth entry with an empty username
# (cosign 2.6.5 measured), which the docker config parser rejects at the
# first registry use: the username is a documented flag, the password never
# leaves standard input.
if ! printf '%s' "$CI_REGISTRY_PASSWORD" | cosign login --username "$CI_REGISTRY_USER" --password-stdin "$SC_REGISTRY"; then
  echo "supply-chain: registry authentication failed for '$SC_REGISTRY'" >&2
  exit 1
fi

key_password=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
if ! COSIGN_PASSWORD="$key_password" \
  cosign generate-key-pair --output-key-prefix "$tmp/cosign"; then
  echo "supply-chain: the Cosign key generation failed" >&2
  exit 1
fi
cp "$tmp/cosign.pub" reports/cosign.pub

# attest_doc DOC TYPE NAME: one signed attestation, then the fetch of the
# attached bundle, validated like every document (present, non-empty, DSSE
# envelope identity). The fetch retries a bounded number of times: measured
# on the first hardened GitHub run (2026-12-10), a fetch immediately after
# a successful attachment returned no attestation on ghcr.io — the
# referrers index's eventual consistency. The fetch is an idempotent read,
# so the retry is transport hygiene, not gate policy; the failure after
# the bound stays fail-closed, naming the document, the attempt count and
# what the last attempt observed (the error exit, the empty fetch, or a
# bundle without the DSSE payload type). The sleep is
# SIGN_FETCH_RETRY_SLEEP (the hermetic tests' seam; 5 seconds).
_retry_bound=4
fetch_bundle() {
  _doc=$1
  _type=$2
  _name=$3
  _out="reports/cosign-$_name.bundle.json"
  _attempt=1
  while [ "$_attempt" -le "$_retry_bound" ]; do
    _rc=0
    cosign download attestation --predicate-type "$_type" "$SC_TARGET" >"$_out" || _rc=$?
    if [ "$_rc" -eq 0 ] && [ -s "$_out" ] \
      && grep -q '"payloadType":"application/vnd.in-toto+json"' "$_out"; then
      return 0
    fi
    if [ "$_rc" -ne 0 ]; then
      _observed="the fetch exited $_rc"
    elif [ -s "$_out" ]; then
      _observed="a bundle without the DSSE payload type"
    else
      _observed="the empty fetch"
    fi
    if [ "$_attempt" -lt "$_retry_bound" ]; then
      sleep "${SIGN_FETCH_RETRY_SLEEP:-5}"
    fi
    _attempt=$((_attempt + 1))
  done
  echo "supply-chain: fetching the attestation bundle of $_doc failed after $_retry_bound attempts ($_observed observed)" >&2
  return 1
}

attest_doc() {
  _doc=$1
  _type=$2
  _name=$3
  if ! COSIGN_PASSWORD="$key_password" \
    cosign attest \
    --predicate "$_doc" \
    --type "$_type" \
    --key "$tmp/cosign.key" \
    --tlog-upload=false \
    --yes \
    "$SC_TARGET"; then
    echo "supply-chain: attesting $_doc failed" >&2
    return 1
  fi
  fetch_bundle "$_doc" "$_type" "$_name"
}

attest_doc reports/sbom.spdx.json spdxjson sbom-spdx
attest_doc reports/sbom.cdx.json cyclonedx sbom-cdx
attest_doc reports/vex.openvex.json openvex vex
# The CBOM's predicate type is the full URI (design D6): cosign fetches
# attestations by predicate type, and the SBOM already owns the `cyclonedx`
# shorthand — a second attestation with that type would make the per-type
# bundle fetch ambiguous.
attest_doc reports/cbom.cdx.json https://cyclonedx.org/capabilities/cbom cbom

# The verification key's own publication (design D4, amended 2026-12-10):
# a fifth attestation, signed by the key itself — self-certifying, and on
# the proven cosign path (the GitLab registry validates every manifest
# media type against its allowlist; the regctl artifact route was
# rejected twice with MANIFEST_INVALID before this moved here). The
# predicate wraps the PEM in JSON (the JSON-safe escaping the PEM needs:
# the newlines); the fetch-back and the signature verification with the
# audited key are the fresh-output check — a tampered registry entry
# fails it, before the job ends.
key_payload=$(awk 'BEGIN{ORS=""} {gsub(/\\/,"\\\\"); gsub(/"/,"\\\""); print $0 "\\n"}' reports/cosign.pub)
printf '{"public_key":"%s"}\n' "$key_payload" >"$tmp/cosign-pub.json"
if ! COSIGN_PASSWORD="$key_password" \
  cosign attest \
  --predicate "$tmp/cosign-pub.json" \
  --type "$KEY_TYPE" \
  --key "$tmp/cosign.key" \
  --tlog-upload=false \
  --yes \
  "$SC_TARGET"; then
  echo "supply-chain: attesting the verification key failed" >&2
  exit 1
fi
fetch_bundle "reports/cosign.pub" "$KEY_TYPE" key || exit 1
if ! cosign verify-attestation \
  --key reports/cosign.pub \
  --insecure-ignore-tlog \
  --type "$KEY_TYPE" \
  "$SC_TARGET" >/dev/null; then
  echo "supply-chain: verifying the verification key's attestation failed" >&2
  exit 1
fi
echo "supply-chain: the verification key's self-signed attestation is published and verified"

if ! COSIGN_PASSWORD="$key_password" \
  cosign sign --key "$tmp/cosign.key" --tlog-upload=false --yes "$SC_TARGET"; then
  echo "supply-chain: signing the image digest failed" >&2
  exit 1
fi

if ! cosign verify --key reports/cosign.pub --insecure-ignore-tlog "$SC_TARGET" >/dev/null; then
  echo "supply-chain: verifying the signature failed" >&2
  exit 1
fi
if ! cosign verify-attestation --key reports/cosign.pub --insecure-ignore-tlog --type spdxjson "$SC_TARGET" >/dev/null; then
  echo "supply-chain: verifying the attestation failed" >&2
  exit 1
fi

echo "supply-chain: the complete signed evidence for $SC_TARGET is published in reports/"
