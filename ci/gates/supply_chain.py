"""Preparations for the supply-chain evidence gate (design D1, D2, D3, D6).

Two preparations — the VEX matcher and the signing mode — each validating
every input its mode needs and writing the mode's contract dotenv, failing
closed and naming what is missing before any tool runs. The sbom mode is a
merged trivial pair (design D5): its wrapper guards the digest contract and
composes the catalogue argv. The document validations the shell script
performed by string surgery become real checks here: format identity, digest
naming, and component-set reconciliation across the two SBOM formats. The
vex mode carries the image blocking verdict (--fail-on from the shared
threshold); the sign mode re-validates the complete document set with no
severity policy of its own (the verdict is the matcher's exit code).

Every tool invocation addresses <registry image path>@<IMAGE_DIGEST> — the
digest recorded by the build job, never a tag. Registry credentials reach
the tools only through their documented environment variables or standard
input; they never enter a contract.
"""

import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    GRYPE_SEVERITIES,
    ContractError,
    lowest_blocking,
    require_blocking_severities,
    require_sha256_digest,
    write_contract,
)

# Documents the later modes consume, with the format identity each must
# carry: (path, label, marker, names the scanned digest?).
SPDX_SBOM = ("reports/sbom.spdx.json", "the SPDX SBOM (reports/sbom.spdx.json)", '"spdxVersion"', True)
CDX_SBOM = ("reports/sbom.cdx.json", "the CycloneDX SBOM (reports/sbom.cdx.json)", '"bomFormat"', True)
SYFT_CATALOGUE = ("reports/sbom.syft.json", "the Syft catalogue (reports/sbom.syft.json)", '"descriptor"', True)
GRYPE_RECORD = ("reports/grype.json", "the scan record (reports/grype.json)", '"matches"', True)
GRYPE_CDX = ("reports/grype.cdx.json", "the Grype CycloneDX report (reports/grype.cdx.json)", '"bomFormat"', False)
GRYPE_SARIF = ("reports/grype.sarif", "the Grype SARIF report (reports/grype.sarif)", '"version"', False)
OPENVEX_DOC = ("reports/vex.openvex.json", "the OpenVEX document (reports/vex.openvex.json)", "https://openvex.dev/ns/", False)

# The CBOM documents (design D5): the two scan passes' outputs and their
# merged document. Unlike the SBOM documents, they name no digest — the
# image pass's input and the attestation carry the linkage.
CBOM_REPO_DOC = ("reports/cbom.repo.cdx.json", "the repository CBOM (reports/cbom.repo.cdx.json)")
CBOM_IMAGE_DOC = ("reports/cbom.image.cdx.json", "the image CBOM (reports/cbom.image.cdx.json)")
MERGED_CBOM_DOC = ("reports/cbom.cdx.json", "the merged CBOM (reports/cbom.cdx.json)")

_PURL_SPDX = re.compile(r'"referenceLocator":\s*"([^"]*)"')
_PURL_CDX = re.compile(r'"purl":\s*"([^"]*)"')


def _require_env(env: Mapping[str, str], name: str, why: str) -> str:
    value = env.get(name, "")
    if not value:
        raise ContractError(f"{name} is not set ({why})")
    return value


def _require_doc(
    repo_root: Path,
    spec: tuple[str, str, str | None, bool],
    digest: str | None = None,
) -> Path:
    """Require a document to exist, be non-empty, and carry its identity.

    With a digest, the document must also name it. Raises ContractError
    naming the document otherwise.
    """
    relative, label, marker, names_digest = spec
    path = repo_root / relative
    if not path.is_file() or path.stat().st_size == 0:
        raise ContractError(f"{label} was not written ('{relative}' missing or empty)")
    text = path.read_text(encoding="utf-8", errors="replace")
    if marker and marker not in text:
        raise ContractError(
            f"{label} does not carry its expected identity ('{marker}' not found)"
        )
    if names_digest and digest and digest not in text:
        raise ContractError(f"{label} does not name the scanned digest {digest}")
    return path


def _require_target(env: Mapping[str, str]) -> tuple[str, str]:
    digest = _require_env(
        env, "IMAGE_DIGEST", "the docker-build job records it"
    )
    require_sha256_digest("IMAGE_DIGEST", digest)
    image_path = _require_env(
        env, "CI_REGISTRY_IMAGE", "the pipeline provides the registry image path"
    )
    return f"{image_path}@{digest}", _require_env(
        env, "CI_REGISTRY", "the pipeline provides the registry address"
    )


def _require_credentials(env: Mapping[str, str]) -> None:
    _require_env(
        env, "CI_REGISTRY_USER", "the pipeline provides the per-job registry user"
    )
    _require_env(
        env,
        "CI_REGISTRY_PASSWORD",
        "the pipeline provides the per-job registry password (environment or"
        " standard input only, never a contract)",
    )


def _reconcile_sbom_components(repo_root: Path) -> None:
    """Both SBOMs must carry the same component set at the purl level.

    The two documents come from one catalogue pass, so a disagreement means
    a truncated or foreign document. Measured on real Syft catalogues: the
    CycloneDX purls are the SPDX purls minus the described image's own
    pkg:oci/ purl (the encoders differ in representation), so every
    CycloneDX component purl must exist in SPDX, and every SPDX purl outside
    that set must be the image itself.
    """
    spdx_text = (repo_root / SPDX_SBOM[0]).read_text(encoding="utf-8", errors="replace")
    cdx_text = (repo_root / CDX_SBOM[0]).read_text(encoding="utf-8", errors="replace")
    spdx_purls = {
        purl
        for purl in _PURL_SPDX.findall(spdx_text)
        if purl.startswith("pkg:")
    }
    cdx_purls = set(_PURL_CDX.findall(cdx_text))
    if not spdx_purls or not cdx_purls:
        raise ContractError("the SBOM documents list no components")
    foreign = sorted(cdx_purls - spdx_purls)
    for purl in foreign:
        raise ContractError(
            "the CycloneDX SBOM lists a component the SPDX SBOM does not"
            f" ('{purl}')"
        )
    for purl in sorted(spdx_purls - cdx_purls):
        if not purl.startswith("pkg:oci/"):
            # The described image itself: SPDX carries it, CycloneDX carries
            # it as its metadata component instead.
            raise ContractError(
                "the SPDX SBOM lists a component the CycloneDX SBOM does not"
                f" ('{purl}')"
            )


def _vex_statement_count(path: Path) -> int:
    """Count the name/status statement pairs of a pretty-printed OpenVEX doc."""
    text = path.read_text(encoding="utf-8", errors="replace")
    statements = json.loads(text) if text.lstrip().startswith(("{", "[")) else {}
    statements_list = statements.get("statements", []) if isinstance(statements, dict) else []
    return len(statements_list)


def _write(contract_path: Path, values: dict[str, str]) -> dict[str, str]:
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def _sbom_values(env: Mapping[str, str]) -> dict[str, str]:
    target, registry = _require_target(env)
    _require_credentials(env)
    return {
        "SC_TARGET": target,
        "SC_REGISTRY": registry,
    }


def prepare_vex(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the vex mode's inputs and write its contract.

    Beyond the sbom inputs: the committed VEX statements, the prefetched
    database, the shared blocking severities, and — as the catalogue's
    consumer — the SBOM catalogue itself, which must name the recorded
    digest. The matcher carries the image blocking verdict: the contract's
    argv includes --fail-on from the shared threshold.
    """
    values = _sbom_values(env)
    digest = require_sha256_digest("IMAGE_DIGEST", env.get("IMAGE_DIGEST", ""))
    fail_on = lowest_blocking(
        require_blocking_severities(env, known=GRYPE_SEVERITIES)
    )
    vex_file = _require_env(env, "VEX_FILE", "the committed OpenVEX statements")
    vex_path = Path(vex_file)
    if not vex_path.is_file() or not os.access(vex_path, os.R_OK):
        raise ContractError(f"VEX_FILE '{vex_file}' does not exist or is unreadable")
    cache_dir = _require_env(
        env, "GRYPE_DB_CACHE_DIR", "the grype-db job sets it"
    )
    if not Path(cache_dir).is_dir() or not any(Path(cache_dir).iterdir()):
        raise ContractError(
            f"no prefetched vulnerability database in '{cache_dir}'"
            " (grype-db must prefetch it first)"
        )
    _require_doc(repo_root, SYFT_CATALOGUE, digest=digest)
    values.update(
        {
            # The catalogue folds into the matcher argv (its only consumer);
            # the pass carries the image blocking verdict.
            "SC_VEX_ARGS": (
                f"sbom:{SYFT_CATALOGUE[0]}"
                f" --fail-on {fail_on}"
                f" --vex {vex_file}"
                " -o json=reports/grype.json"
                " -o cyclonedx-json=reports/grype.cdx.json"
                " -o sarif=reports/grype.sarif"
            ),
            "SC_VEX_FILE": vex_file,
            "SC_DB_CACHE_DIR": cache_dir,
        }
    )
    return _write(contract_path, values)


def _require_cyclonedx_16(repo_root: Path, relative: str, label: str) -> Path:
    """Require a CBOM document: present, non-empty, valid JSON, declaring
    the CycloneDX format at spec version 1.6.

    Raises ContractError naming the document otherwise. This is the whole
    CBOM format verdict: no content policy is applied here (design D5).
    """
    path = repo_root / relative
    if not path.is_file() or path.stat().st_size == 0:
        raise ContractError(f"{label} was not written ('{relative}' missing or empty)")
    text = path.read_text(encoding="utf-8", errors="replace")
    if not text.strip():
        raise ContractError(f"{label} is empty ('{relative}')")
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise ContractError(
            f"{label} is not valid JSON ('{relative}': {error.msg})"
        ) from error
    if not isinstance(document, dict) or document.get("bomFormat") != "CycloneDX":
        raise ContractError(
            f"{label} is not a CycloneDX document"
            f" ('{relative}' carries no CycloneDX format identity)"
        )
    if document.get("specVersion") != "1.6":
        raise ContractError(
            f"{label} does not declare spec version 1.6"
            f" ('{relative}' carries '{document.get('specVersion')}')"
        )
    return path


def _merge_cbom_documents(repo_doc: dict, image_doc: dict) -> dict:
    """The merged document: the component union of both inputs.

    cyclonedx-cli's merge was measured (2026-12-02, v0.33.1 — the newest
    release) to inject `"state": "null"` strings into
    relatedCryptoMaterialProperties and `"size": 0` fields, turning valid
    input documents into schema-invalid output — reproducible on a single
    input, with no upstream fix. The union is therefore gate logic here:
    the repository document first (its metadata subject is the project —
    the image document carries none), the image document's components
    deduplicated by identity (bom-ref, else name@version) after it.
    """
    merged = json.loads(json.dumps(repo_doc))
    components: dict[str, dict] = {}
    for component in [*repo_doc.get("components", []), *image_doc.get("components", [])]:
        reference = component.get("bom-ref")
        key = (
            f"ref:{reference}"
            if reference
            else f"name:{component.get('name')}@{component.get('version')}"
        )
        if key not in components:
            components[key] = component
    merged["components"] = list(components.values())
    return merged


def prepare_cbom(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate both CBOM documents, merge them, and write the contract.

    The merged trivial pair rule (design D5): the two scan passes' wrappers
    guard their own outputs, so this preparation's non-trivial work is the
    document validation — each document must be a CycloneDX 1.6 JSON
    document — and the component-union merge into the merged document, plus
    the complete validation argv. The env carries nothing: the passes'
    outputs and the pinned spec version are the only inputs.
    """
    repo_doc_path = _require_cyclonedx_16(repo_root, *CBOM_REPO_DOC)
    image_doc_path = _require_cyclonedx_16(repo_root, *CBOM_IMAGE_DOC)
    merged = _merge_cbom_documents(
        json.loads(repo_doc_path.read_text(encoding="utf-8", errors="replace")),
        json.loads(image_doc_path.read_text(encoding="utf-8", errors="replace")),
    )
    merged_path = repo_root / MERGED_CBOM_DOC[0]
    merged_path.parent.mkdir(parents=True, exist_ok=True)
    merged_path.write_text(json.dumps(merged, indent=1) + "\n", encoding="utf-8")
    return _write(
        contract_path,
        {
            # The validation exit code is the schema verdict — the only
            # verdict in the chain (a format verdict, not a content policy);
            # the merged document is pinned to 1.6 — theia emits 1.6 only
            # and the inputs are 1.6.
            "CBOM_VALIDATE_ARGS": (
                "--input-file reports/cbom.cdx.json"
                " --input-version v1_6 --fail-on-errors"
            ),
        },
    )


def prepare_sign(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate every document and write the contract.

    Defense in depth: the documents arrive as artifacts of the earlier jobs;
    this preparation re-validates all of them (format identity, digest
    naming, component reconciliation, the published VEX equal to the
    committed one with non-empty statements) before anything is signed. The
    severity verdict is the matcher pass's own --fail-on exit code — this
    preparation applies no severity policy of its own, and a missing
    container-scan report is no input at all (the container scan is gone).
    """
    values = _sbom_values(env)
    digest = require_sha256_digest("IMAGE_DIGEST", env.get("IMAGE_DIGEST", ""))
    for spec in (SPDX_SBOM, CDX_SBOM, SYFT_CATALOGUE, GRYPE_RECORD, GRYPE_CDX, GRYPE_SARIF, OPENVEX_DOC):
        _require_doc(repo_root, spec, digest=digest)
    _reconcile_sbom_components(repo_root)
    # The merged CBOM joins the validated document set (design D6): the
    # driver attests exactly what this preparation validated, and a failed
    # CBOM generation blocks here as it blocked the merge pass.
    _require_cyclonedx_16(repo_root, *MERGED_CBOM_DOC)
    vex_file = _require_env(env, "VEX_FILE", "the committed OpenVEX statements")
    committed = Path(vex_file)
    if not committed.is_file() or not os.access(committed, os.R_OK):
        raise ContractError(f"VEX_FILE '{vex_file}' does not exist or is unreadable")
    published = repo_root / OPENVEX_DOC[0]
    if committed.read_bytes() != published.read_bytes():
        raise ContractError(
            "the published OpenVEX does not match the committed statements"
            f" ({OPENVEX_DOC[0]})"
        )
    if _vex_statement_count(committed) == 0:
        raise ContractError("the committed VEX carries no statements")
    values.update({"SC_VEX_FILE": vex_file})
    return _write(contract_path, values)


def main() -> int:
    """The CI preparation entry: one mode per invocation.

    The sbom mode is gone (design D5): its trivial pair merged into the
    catalogue wrapper, which guards its own inputs.
    """
    usage = "usage: python3 -m gates.supply_chain vex|sign|cbom"
    if len(sys.argv) != 2 or sys.argv[1] not in ("vex", "sign", "cbom"):
        print(usage, file=sys.stderr)
        return 2
    mode = sys.argv[1]
    repo_root = Path(__file__).resolve().parents[2]
    prepare = {"vex": prepare_vex, "sign": prepare_sign, "cbom": prepare_cbom}[mode]
    try:
        prepare(
            repo_root,
            dict(os.environ),
            repo_root / "reports" / f"supply-chain-{mode}.env",
        )
    except ContractError as error:
        print(f"supply-chain: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
