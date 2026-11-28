#!/bin/sh
# Supply-chain evidence gate (design D3, D5): the evidence sequence against
# the staged image digest, delivered as three sequential jobs — one mode per
# job, each failing closed at its first failure:
#   ci/supply-chain.sh sbom   validate the inputs, catalogue the SBOM with
#                             Syft (SPDX + CycloneDX, one pass), validate
#                             both documents
#   ci/supply-chain.sh vex    validate the committed VEX input and the
#                             prefetched database, match with Grype (updates
#                             disabled), validate the scan record and the
#                             OpenVEX it is derived from
#   ci/supply-chain.sh sign   validate every document, generate the ephemeral
#                             key pair, attach three signed attestations,
#                             sign the digest, verify offline
# The jobs chain through needs:, so a failed mode prevents every later one
# from starting and no later attestation is reported as successful evidence.
# Whatever a mode wrote stays published (artifacts with when: always).
# Every tool invocation addresses <registry image path>@<IMAGE_DIGEST> —
# the digest recorded by the build job (reports/image.env, a dotenv
# artifact), never a tag. Registry credentials reach the tools only through
# their documented environment variables or standard input — never as
# arguments, never in a log line. The step produces evidence only: it
# carries no severity threshold and no advisory mode. Its single re-gate is
# the divergence check (design D10): a HIGH/CRITICAL finding the container
# scan did not report at all fails the vex mode.
# Inputs (all required, provided by the pipeline):
#   IMAGE_DIGEST           the digest the build job recorded (every mode)
#   CI_REGISTRY            registry address, the Cosign login target
#   CI_REGISTRY_IMAGE      registry image path, the target every tool scans
#   CI_REGISTRY_USER       per-job ephemeral registry user
#   CI_REGISTRY_PASSWORD   per-job ephemeral registry password (stdin only)
#   VEX_FILE               the committed OpenVEX statements (vex and sign)
#   GRYPE_DB_CACHE_DIR     the database the grype-db job prefetched (vex)
set -eu

cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
mkdir -p reports
. ./ci/lib.sh

mode=${1:-}
case $mode in
  sbom | vex | sign) ;;
  *)
    echo "supply-chain: unknown or missing mode (usage: ci/supply-chain.sh sbom|vex|sign)" >&2
    exit 1
    ;;
esac

# --- Validate the shared inputs --------------------------------------------
# Every failure names what is missing; nothing runs until every input the
# mode needs is present (the stub/tool log staying empty proves it under
# test).

digest=${IMAGE_DIGEST:-}
if [ -z "$digest" ]; then
  echo "supply-chain: IMAGE_DIGEST is not set (the docker-build job records it)" >&2
  exit 1
fi
digest_hex=${digest#sha256:}
case $digest in
  sha256:*) ;;
  *)
    echo "supply-chain: IMAGE_DIGEST is not a sha256 digest ('$digest')" >&2
    exit 1
    ;;
esac
case $digest_hex in
  '' | *[!0-9a-f]*)
    echo "supply-chain: IMAGE_DIGEST is not a sha256 digest ('$digest')" >&2
    exit 1
    ;;
esac
if [ "${#digest_hex}" -ne 64 ]; then
  echo "supply-chain: IMAGE_DIGEST is not a sha256 digest ('$digest')" >&2
  exit 1
fi

image_path=${CI_REGISTRY_IMAGE:-}
if [ -z "$image_path" ]; then
  echo "supply-chain: CI_REGISTRY_IMAGE is not set (the pipeline provides the registry image path)" >&2
  exit 1
fi
registry=${CI_REGISTRY:-}
if [ -z "$registry" ]; then
  echo "supply-chain: CI_REGISTRY is not set (the pipeline provides the registry address)" >&2
  exit 1
fi
registry_user=${CI_REGISTRY_USER:-}
if [ -z "$registry_user" ]; then
  echo "supply-chain: CI_REGISTRY_USER is not set (the pipeline provides the per-job registry user)" >&2
  exit 1
fi
registry_password=${CI_REGISTRY_PASSWORD:-}
if [ -z "$registry_password" ]; then
  echo "supply-chain: CI_REGISTRY_PASSWORD is not set (the pipeline provides the per-job registry password)" >&2
  exit 1
fi

case $mode in
  sbom) require_cmd syft || exit 1 ;;
  vex) require_cmd grype || exit 1 ;;
  sign) require_cmd cosign || exit 1 ;;
esac

target="$image_path@$digest"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# require_doc FILE LABEL MARKER [digest]: the document exists, is non-empty,
# and carries its expected format identity; with "digest", it must also name
# the scanned digest (the SBOMs and the scan record do, the VEX does not —
# it names package PURLs). A document that cannot be validated is never
# attested.
require_doc() {
  if [ ! -s "$1" ]; then
    echo "supply-chain: $2 was not written ('$1' missing or empty)" >&2
    return 1
  fi
  if ! grep -q -- "$3" "$1"; then
    echo "supply-chain: $2 does not carry its expected identity ('$3' not found in '$1')" >&2
    return 1
  fi
  if [ "${4:-}" = digest ] && ! grep -qF -- "$digest" "$1"; then
    echo "supply-chain: $2 does not name the scanned digest $digest" >&2
    return 1
  fi
}

# validate_sbom_docs: both SBOM documents exist, are non-empty, carry their
# format identity and the scanned digest, and list the same component set
# (the two documents come from one catalogue pass, so a disagreement means a
# truncated or foreign document).
validate_sbom_docs() {
  if ! require_doc reports/sbom.spdx.json "the SPDX SBOM (reports/sbom.spdx.json)" '"spdxVersion"' digest; then
    return 1
  fi
  if ! require_doc reports/sbom.cdx.json "the CycloneDX SBOM (reports/sbom.cdx.json)" '"bomFormat"' digest; then
    return 1
  fi
  # Both SBOMs must carry the same component set (the two documents come
  # from one catalogue pass, so a disagreement means a truncated or foreign
  # document). Measured on real Syft 1.57.2 catalogues (alpine and debian):
  # the CycloneDX purl *properties* are exactly the SPDX purl properties
  # minus the described image's own pkg:oci/ purl — the encoders differ in
  # representation (CycloneDX purl-shaped bom-refs carry a package-id
  # qualifier, deb source packages have no SPDX purl, SPDX describes the
  # image itself), so the sets are compared at the purl-property level:
  # every CycloneDX component purl must exist in SPDX, and every SPDX purl
  # outside that set must be the image itself.
  grep -o '"referenceLocator": *"[^"]*"' reports/sbom.spdx.json |
    sed 's/.*"referenceLocator": *"//;s/"$//' |
    grep '^pkg:' | sort -u >"$tmp/spdx.purls"
  grep -o '"purl": *"[^"]*"' reports/sbom.cdx.json |
    sed 's/.*"purl": *"//;s/"$//' | sort -u >"$tmp/cdx.purls"
  if [ ! -s "$tmp/spdx.purls" ] || [ ! -s "$tmp/cdx.purls" ]; then
    echo "supply-chain: the SBOM documents list no components" >&2
    return 1
  fi
  while IFS= read -r purl; do
    if ! grep -qFx -- "$purl" "$tmp/spdx.purls"; then
      echo "supply-chain: the CycloneDX SBOM lists a component the SPDX SBOM does not ('$purl')" >&2
      return 1
    fi
  done <"$tmp/cdx.purls"
  comm -23 "$tmp/spdx.purls" "$tmp/cdx.purls" >"$tmp/spdx-only.purls"
  while IFS= read -r purl; do
    case $purl in
      pkg:oci/*) ;;  # the described image itself: SPDX carries it, CycloneDX
      #              carries it as its metadata component instead
      *)
        echo "supply-chain: the SPDX SBOM lists a component the CycloneDX SBOM does not ('$purl')" >&2
        return 1
        ;;
    esac
  done <"$tmp/spdx-only.purls"
}

# vex_pairs FILE: prints one "vulnerability status" pair per statement, the
# name and the status that follows it in the pretty-printed document.
vex_pairs() {
  awk '
    /"name"/ && match($0, /"name"[^"]*"[^"]*"/) {
      v = substr($0, RSTART, RLENGTH)
      sub(/^"name"[^"]*"/, "", v)
      sub(/"$/, "", v)
      cve = v
    }
    /"status"/ && match($0, /"status"[^"]*"[^"]*"/) {
      s = substr($0, RSTART, RLENGTH)
      sub(/^"status"[^"]*"/, "", s)
      sub(/"$/, "", s)
      if (cve != "") print cve, s
    }
  ' "$1"
}

# validate_vex_docs: the published OpenVEX is the committed document and the
# scan record exists; every committed statement keeps its status in the
# published VEX, and a statement-less VEX is never published ("no
# empty-but-valid VEX"). Requires VEX_FILE (the committed input) to be
# readable — a requirement of the vex and sign modes only; the sbom mode
# runs without it.
case $mode in
  vex | sign)
    vex_file=${VEX_FILE:-}
    if [ -z "$vex_file" ]; then
      echo "supply-chain: VEX_FILE is not set (the committed OpenVEX statements)" >&2
      exit 1
    fi
    if [ ! -f "$vex_file" ] || [ ! -r "$vex_file" ]; then
      echo "supply-chain: VEX_FILE '$vex_file' does not exist or is unreadable" >&2
      exit 1
    fi
    ;;
esac
validate_vex_docs() {
  if ! require_doc reports/grype.json "the scan record (reports/grype.json)" '"matches"' digest; then
    return 1
  fi
  if ! require_doc reports/grype.cdx.json "the Grype CycloneDX report (reports/grype.cdx.json)" '"bomFormat"'; then
    return 1
  fi
  if ! require_doc reports/grype.sarif "the Grype SARIF report (reports/grype.sarif)" '"version"'; then
    return 1
  fi
  if ! require_doc reports/vex.openvex.json "the OpenVEX document (reports/vex.openvex.json)" 'https://openvex.dev/ns/'; then
    return 1
  fi
  if ! cmp -s "$vex_file" reports/vex.openvex.json; then
    echo "supply-chain: the published OpenVEX does not match the committed statements (reports/vex.openvex.json)" >&2
    return 1
  fi
  vex_pairs "$vex_file" >"$tmp/vex.in"
  if [ ! -s "$tmp/vex.in" ]; then
    echo "supply-chain: the committed VEX carries no statements" >&2
    return 1
  fi
}

case $mode in
  # --- sbom: one Syft catalogue pass, both CRA-recognised formats -----------
  sbom)
    # The staged digest is the only address (D5); the credentials reach Syft
    # through its documented environment variables (D5), never as arguments.
    # The native Syft document is written too: it is the catalogue the vex
    # mode's matcher consumes, so the matcher never contacts the registry.
    if ! SYFT_REGISTRY_AUTH_AUTHORITY="$registry" \
      SYFT_REGISTRY_AUTH_USERNAME="$registry_user" \
      SYFT_REGISTRY_AUTH_PASSWORD="$registry_password" \
      syft "$target" \
      -o spdx-json=reports/sbom.spdx.json \
      -o cyclonedx-json=reports/sbom.cdx.json \
      -o syft-json=reports/sbom.syft.json; then
      echo "supply-chain: the Syft catalogue pass failed" >&2
      exit 1
    fi
    if ! require_doc reports/sbom.syft.json "the Syft catalogue (reports/sbom.syft.json)" '"descriptor"' digest; then
      exit 1
    fi
    validate_sbom_docs || exit 1
    echo "supply-chain: the SBOM of $target is published in reports/"
    ;;

  # --- vex: Grype over the same digest, prefetched database, no download ----
  vex)
    cache_dir=${GRYPE_DB_CACHE_DIR:-}
    if [ -z "$cache_dir" ]; then
      echo "supply-chain: GRYPE_DB_CACHE_DIR is not set (the grype-db job sets it)" >&2
      exit 1
    fi
    if [ ! -d "$cache_dir" ] || [ -z "$(ls "$cache_dir" 2>/dev/null)" ]; then
      echo "supply-chain: no prefetched vulnerability database in '$cache_dir' (grype-db must prefetch it first)" >&2
      exit 1
    fi
    # The matcher consumes the catalogue the sbom mode produced from the
    # staged digest — never the registry, never a download (the input is
    # validated to name the recorded digest first). The committed statements
    # are its --vex input; Grype applies OpenVEX but has no OpenVEX output
    # format (measured on 0.122.1), so the published OpenVEX is the
    # committed document itself, published after the matcher succeeded. No
    # conversion happens. The matcher also publishes its own CycloneDX and
    # SARIF reports of the same scan. Updates are disabled and the database
    # comes from the grype-db job's prefetched cache, which reaches the
    # matcher unchanged through GRYPE_DB_CACHE_DIR. The pass carries no
    # severity threshold of its own: it produces evidence, the CRITICAL/HIGH
    # verdict stays with the container scan — its single re-gate is the
    # divergence check below.
    if [ ! -s reports/sbom.syft.json ]; then
      echo "supply-chain: the matcher received no catalogue (reports/sbom.syft.json missing — the sbom job must run first)" >&2
      exit 1
    fi
    if ! require_doc reports/sbom.syft.json "the matcher's catalogue input (reports/sbom.syft.json)" '"descriptor"' digest; then
      exit 1
    fi

    if ! GRYPE_DB_AUTO_UPDATE=false \
      grype "sbom:reports/sbom.syft.json" \
      --vex "$vex_file" \
      -o json=reports/grype.json \
      -o cyclonedx-json=reports/grype.cdx.json \
      -o sarif=reports/grype.sarif; then
      echo "supply-chain: the Grype matcher pass failed" >&2
      exit 1
    fi
    if ! require_doc reports/grype.json "the scan record (reports/grype.json)" '"matches"' digest; then
      exit 1
    fi
    if ! require_doc reports/grype.cdx.json "the Grype CycloneDX report (reports/grype.cdx.json)" '"bomFormat"'; then
      exit 1
    fi
    if ! require_doc reports/grype.sarif "the Grype SARIF report (reports/grype.sarif)" '"version"'; then
      exit 1
    fi

    # --- Divergence gate ------------------------------------------------
    # The only re-gate this step carries: a HIGH/CRITICAL finding the
    # container scan did not report at all means a gap in one of the two
    # advisory databases, and blocks. Findings the container scan reported
    # keep their verdict there (no severity threshold of its own). The
    # identifiers reconcile across aliases: a Grype finding counts as
    # reported when its primary id or any of its related ids (CVE/GHSA) is
    # in the container scan's report.
    trivy_sarif=${TRIVY_SARIF:-reports/trivy-image.sarif}
    if [ ! -f "$trivy_sarif" ] || [ ! -r "$trivy_sarif" ] || [ ! -s "$trivy_sarif" ]; then
      echo "supply-chain: the container scan report is missing ('$trivy_sarif' — the container-scan job must run first)" >&2
      exit 1
    fi
    grep -o '"ruleId": *"[^"]*"' "$trivy_sarif" |
      sed 's/.*"ruleId": *"//;s/"$//' | sort -u >"$tmp/trivy.ids"
    # Grype's scan record is a single-line JSON document (measured): split
    # it on the match-object boundaries so each match lands on one line.
    # A finding the committed VEX suppresses (vex-status not_affected) is
    # not a match: Grype moves it out of `matches` into the document's
    # `ignoredMatches` array (measured on 0.122.1, design D10) — and the
    # array boundary is not a split point, so a suppressed entry would
    # otherwise share a line with the last live match and inherit its
    # verdict. Cut the record there: the gate judges live matches only.
    sed 's/"ignoredMatches":\[.*//' reports/grype.json >"$tmp/grype.matches"
    sed 's/},{"vulnerability"/}\n{"vulnerability"/g' "$tmp/grype.matches" >"$tmp/grype.lines"
    grep '"vulnerability":{"id"' "$tmp/grype.lines" |
      while IFS= read -r match; do
        severity=$(printf '%s\n' "$match" |
          grep -o '"severity":"[A-Za-z]*"' | head -1 | sed 's/.*:"//;s/"$//')
        case $severity in
          High | Critical | HIGH | CRITICAL) ;;
          *) continue ;;
        esac
        ids=$(printf '%s\n' "$match" |
          grep -o '"vulnerability":{"id":"[^"]*"' | sed 's/.*"id":"//;s/"$//')
        case $match in
          *'"relatedVulnerabilities":['*)
            ids="$ids
$(printf '%s\n' "$match" |
              sed 's/.*"relatedVulnerabilities":\[//;s/\],"matchDetails".*//' |
              grep -o '"id":"[^"]*"' | sed 's/.*"id":"//;s/"$//')"
            ;;
        esac
        # The finding is reported when any of its identifiers (primary or
        # related, CVE or GHSA) appears in the container scan's report.
        reported=0
        for id in $ids; do
          if grep -qFx -- "$id" "$tmp/trivy.ids"; then
            reported=1
            break
          fi
        done
        if [ "$reported" -eq 0 ]; then
          printf '%s\n' $ids
        fi
      done | sort -u >"$tmp/grype.divergent"
    divergent=$(cat "$tmp/grype.divergent")
    if [ -n "$divergent" ]; then
      echo "supply-chain: the matcher found HIGH/CRITICAL finding(s) the container scan did not report:" >&2
      printf '%s\n' "$divergent" >&2
      exit 1
    fi
    cp "$vex_file" reports/vex.openvex.json
    validate_vex_docs || exit 1
    echo "supply-chain: the VEX of $target is published in reports/"
    ;;

  # --- sign: key pair, attestations, signature, offline verification --------
  sign)
    # Defense in depth: the documents arrive as artifacts of the earlier
    # jobs; this mode re-validates all of them before anything is signed.
    validate_sbom_docs || exit 1
    validate_vex_docs || exit 1

    # Authenticate with the ephemeral per-job credentials: the username is
    # not a secret and reaches login as its documented flag; the password
    # never leaves standard input. Login without a username stores an auth
    # entry with an empty username (cosign 2.6.5 measured), which the docker
    # config parser rejects at the first registry use (design D4).
    if ! printf '%s' "$registry_password" | cosign login --username "$registry_user" --password-stdin "$registry"; then
      echo "supply-chain: registry authentication failed for '$registry'" >&2
      exit 1
    fi

    # The key pair is generated into the job's temporary directory (removed
    # by the trap): the password protecting the private key reaches Cosign
    # only through COSIGN_PASSWORD for the signing steps — never as an
    # argument, never in a log line — and the private key itself is never
    # published. Only the public key is (reports/cosign.pub).
    key_password=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
    if ! COSIGN_PASSWORD="$key_password" \
      cosign generate-key-pair --output-key-prefix "$tmp/cosign"; then
      echo "supply-chain: the Cosign key generation failed" >&2
      exit 1
    fi
    cp "$tmp/cosign.pub" reports/cosign.pub

    # One signed in-toto attestation per document (three), attached to the
    # digest; the published bundle is the attached attestation itself,
    # fetched by predicate type right after attachment — the evidence under
    # reports/ is what the registry holds, never a second signing pass
    # (cosign 2.6.5 measured: no local bundle flag; design D4). A failed
    # attachment or fetch stops the mode before any later one, so no later
    # attestation is reported as successful evidence.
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
        "$target"; then
        echo "supply-chain: attesting $_doc failed" >&2
        return 1
      fi
      # The fetch is validated like every document: present, non-empty, and
      # carrying the DSSE envelope identity (an empty or foreign payload is
      # never published as evidence).
      if ! cosign download attestation --predicate-type "$_type" \
        "$target" >"reports/cosign-$_name.bundle.json" ||
        [ ! -s "reports/cosign-$_name.bundle.json" ] ||
        ! grep -q '"payloadType":"application/vnd.in-toto+json"' \
          "reports/cosign-$_name.bundle.json"; then
        echo "supply-chain: fetching the attestation bundle of $_doc failed" >&2
        return 1
      fi
    }
    attest_doc reports/sbom.spdx.json spdxjson sbom-spdx || exit 1
    attest_doc reports/sbom.cdx.json cyclonedx sbom-cdx || exit 1
    attest_doc reports/vex.openvex.json openvex vex || exit 1

    if ! COSIGN_PASSWORD="$key_password" \
      cosign sign --key "$tmp/cosign.key" --tlog-upload=false --yes "$target"; then
      echo "supply-chain: signing the image digest failed" >&2
      exit 1
    fi

    # Offline verification with the published public key: no OIDC identity
    # claims and no transparency log are involved (design D4, D7). Either
    # failure is the mode's verdict. The verifier's transcript (the checks
    # and the payload dump) goes to standard output and is discarded: the
    # verdict is the exit code and the pipeline log carries no payload dump,
    # while standard error is untouched so a failure still names its cause.
    if ! cosign verify --key reports/cosign.pub --insecure-ignore-tlog "$target" >/dev/null; then
      echo "supply-chain: verifying the signature failed" >&2
      exit 1
    fi
    if ! cosign verify-attestation --key reports/cosign.pub --insecure-ignore-tlog --type spdxjson "$target" >/dev/null; then
      echo "supply-chain: verifying the attestation failed" >&2
      exit 1
    fi

    echo "supply-chain: the complete signed evidence for $target is published in reports/"
    ;;
esac
