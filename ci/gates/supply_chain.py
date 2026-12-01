"""Preparations for the supply-chain evidence gate (design D1, D2, D6).

One module, three preparations — one per mode — each validating every input
its mode needs and writing the mode's contract dotenv, failing closed and
naming what is missing before any tool runs. The document validations the
shell script performed by string surgery become real checks here: format
identity, digest naming, component-set reconciliation across the two SBOM
formats, and the divergence cross-check against the container scan's report.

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

from gates.contracts import ContractError, require_sha256_digest, write_contract

# Documents the later modes consume, with the format identity each must
# carry: (path, label, marker, names the scanned digest?).
SPDX_SBOM = ("reports/sbom.spdx.json", "the SPDX SBOM (reports/sbom.spdx.json)", '"spdxVersion"', True)
CDX_SBOM = ("reports/sbom.cdx.json", "the CycloneDX SBOM (reports/sbom.cdx.json)", '"bomFormat"', True)
SYFT_CATALOGUE = ("reports/sbom.syft.json", "the Syft catalogue (reports/sbom.syft.json)", '"descriptor"', True)
GRYPE_RECORD = ("reports/grype.json", "the scan record (reports/grype.json)", '"matches"', True)
GRYPE_CDX = ("reports/grype.cdx.json", "the Grype CycloneDX report (reports/grype.cdx.json)", '"bomFormat"', False)
GRYPE_SARIF = ("reports/grype.sarif", "the Grype SARIF report (reports/grype.sarif)", '"version"', False)
OPENVEX_DOC = ("reports/vex.openvex.json", "the OpenVEX document (reports/vex.openvex.json)", "https://openvex.dev/ns/", False)
TRIVY_SARIF = ("reports/trivy-image.sarif", "the container scan report (reports/trivy-image.sarif)", None, False)

_PURL_SPDX = re.compile(r'"referenceLocator":\s*"([^"]*)"')
_PURL_CDX = re.compile(r'"purl":\s*"([^"]*)"')
_SEVERITY_BLOCKING = frozenset({"high", "critical"})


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


def _divergent_findings(repo_root: Path, trivy_sarif: Path) -> list[str]:
    """HIGH/CRITICAL findings the container scan did not report at all.

    The identifiers reconcile across aliases: a Grype finding counts as
    reported when its primary id or any of its related ids (CVE/GHSA) is in
    the container scan's report. Grype's `matches` array holds the live
    findings only — a finding a VEX statement suppresses moves to
    `ignoredMatches` (measured on 0.122.1) — so parsing the document as JSON
    judges live matches only, by construction.
    """
    trivy_ids = set(
        re.findall(r'"ruleId":\s*"([^"]*)"', trivy_sarif.read_text(encoding="utf-8", errors="replace"))
    )
    record = json.loads((repo_root / GRYPE_RECORD[0]).read_text(encoding="utf-8"))
    divergent: list[str] = []
    for match in record.get("matches", []):
        vulnerability = match.get("vulnerability", {})
        severity = str(vulnerability.get("severity", "")).lower()
        if severity not in _SEVERITY_BLOCKING:
            continue
        ids = {vulnerability.get("id", "")}
        ids.update(
            related.get("id", "")
            for related in vulnerability.get("relatedVulnerabilities", [])
        )
        ids.discard("")
        if not ids & trivy_ids:
            divergent.extend(sorted(ids))
    return sorted(set(divergent))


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
        # The complete catalogue argv: the staged digest and the three
        # documented outputs (the evidence layout is frozen).
        "SC_SBOM_ARGS": (
            f"{target}"
            " -o spdx-json=reports/sbom.spdx.json"
            " -o cyclonedx-json=reports/sbom.cdx.json"
            " -o syft-json=reports/sbom.syft.json"
        ),
    }


def prepare_sbom(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the sbom mode's inputs and write its contract."""
    return _write(contract_path, _sbom_values(env))


def prepare_vex(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the vex mode's inputs and write its contract.

    Beyond the sbom inputs: the committed VEX statements, the prefetched
    database, the container scan's report, and — as the catalogue's
    consumer — the SBOM catalogue itself, which must name the recorded
    digest.
    """
    values = _sbom_values(env)
    digest = require_sha256_digest("IMAGE_DIGEST", env.get("IMAGE_DIGEST", ""))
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
    _require_doc(repo_root, TRIVY_SARIF)
    values.update(
        {
            # The catalogue folds into the matcher argv (its only consumer).
            "SC_VEX_ARGS": (
                f"sbom:{SYFT_CATALOGUE[0]}"
                f" --vex {vex_file}"
                " -o json=reports/grype.json"
                " -o cyclonedx-json=reports/grype.cdx.json"
                " -o sarif=reports/grype.sarif"
            ),
            "SC_VEX_FILE": vex_file,
            "SC_DB_CACHE_DIR": cache_dir,
            "SC_TRIVY_SARIF": TRIVY_SARIF[0],
        }
    )
    return _write(contract_path, values)


def prepare_sign(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate every document, cross-check divergences, write the contract.

    Defense in depth: the documents arrive as artifacts of the earlier jobs;
    this preparation re-validates all of them (format identity, digest
    naming, component reconciliation, the published VEX equal to the
    committed one with non-empty statements) and runs the divergence
    cross-check — a HIGH/CRITICAL finding the container scan did not report
    at all fails here, naming it — before anything is signed.
    """
    values = _sbom_values(env)
    digest = require_sha256_digest("IMAGE_DIGEST", env.get("IMAGE_DIGEST", ""))
    for spec in (SPDX_SBOM, CDX_SBOM, SYFT_CATALOGUE, GRYPE_RECORD, GRYPE_CDX, GRYPE_SARIF, OPENVEX_DOC):
        _require_doc(repo_root, spec, digest=digest)
    _reconcile_sbom_components(repo_root)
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
    trivy_sarif = _require_doc(repo_root, TRIVY_SARIF)
    divergent = _divergent_findings(repo_root, trivy_sarif)
    if divergent:
        raise ContractError(
            "divergence: the matcher found HIGH/CRITICAL finding(s) the"
            " container scan did not report: " + ", ".join(divergent)
        )
    values.update({"SC_VEX_FILE": vex_file})
    return _write(contract_path, values)


def main() -> int:
    """The CI preparation entry: one mode per invocation."""
    usage = "usage: python3 -m gates.supply_chain sbom|vex|sign"
    if len(sys.argv) != 2 or sys.argv[1] not in ("sbom", "vex", "sign"):
        print(usage, file=sys.stderr)
        return 2
    mode = sys.argv[1]
    repo_root = Path(__file__).resolve().parents[2]
    prepare = {"sbom": prepare_sbom, "vex": prepare_vex, "sign": prepare_sign}[mode]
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
