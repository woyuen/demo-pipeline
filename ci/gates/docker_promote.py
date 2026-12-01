"""Preparation for the image promotion gate (design D1, D2): audit the
complete evidence set and the digest equality, then write the contract dotenv
consumed by the ci/run-docker-promote.sh wrapper.

The promotion is the one consumer that needs the complete evidence set, so
its preparation audits it: every expected report exists and is non-empty,
and the digest the build recorded equals the digest the scan consumed. Any
gap fails the audit, naming the artifact, before anything is promoted.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    ContractError,
    require_git_sha,
    require_sha256_digest,
    write_contract,
)

# The complete evidence set the promotion audits, relative to the repository
# root: the report every gate publishes, even on failure.
EVIDENCE_REPORTS = (
    "reports/semgrep.sarif",
    "reports/kingfisher.sarif",
    "reports/trivy-sca.sarif",
    "reports/trivy-iac.sarif",
    "reports/trivy-image.sarif",
    "reports/sbom.spdx.json",
    "reports/sbom.cdx.json",
    "reports/sbom.syft.json",
    "reports/grype.json",
    "reports/grype.cdx.json",
    "reports/grype.sarif",
    "reports/vex.openvex.json",
    "reports/cosign.pub",
    "reports/cosign-sbom-spdx.bundle.json",
    "reports/cosign-sbom-cdx.bundle.json",
    "reports/cosign-vex.bundle.json",
    "reports/image-digest.txt",
)

_REQUIRED_ENV = (
    "CI_REGISTRY",
    "CI_REGISTRY_IMAGE",
    "CI_REGISTRY_USER",
    "CI_REGISTRY_PASSWORD",
)


def _audit_evidence(repo_root: Path) -> None:
    for report in EVIDENCE_REPORTS:
        path = repo_root / report
        if not path.is_file() or path.stat().st_size == 0:
            raise ContractError(
                f"promote: the evidence set is incomplete: '{report}' is missing"
                " or empty"
            )


def _require_digest_equality(repo_root: Path, scanned: str) -> None:
    recorded = (repo_root / "reports" / "image-digest.txt").read_text(
        encoding="utf-8"
    ).strip()
    if recorded != scanned:
        raise ContractError(
            "promote: digest mismatch: the build recorded"
            f" {recorded}, the scan consumed {scanned}"
        )


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Audit the evidence set and write the promotion contract.

    Raises ContractError naming the offending artifact when a report of the
    evidence set is missing or empty, when the recorded and scanned digests
    differ, when the scanned digest is not a sha256 identity, or when a
    registry variable or the commit under build is missing.
    """
    scanned = env.get("IMAGE_DIGEST", "")
    if not scanned:
        raise ContractError(
            "IMAGE_DIGEST is not set (the docker-build job records it)"
        )
    require_sha256_digest("IMAGE_DIGEST", scanned)
    for name in _REQUIRED_ENV:
        if not env.get(name):
            raise ContractError(
                f"{name} is not set (the pipeline provides the per-job registry"
                " credentials and address)"
            )
    commit = env.get("CI_COMMIT_SHA", "")
    if not commit:
        raise ContractError(
            "CI_COMMIT_SHA is not set (the pipeline provides the commit under build)"
        )
    require_git_sha("CI_COMMIT_SHA", commit)
    _audit_evidence(repo_root)
    _require_digest_equality(repo_root, scanned)
    image_path = env["CI_REGISTRY_IMAGE"]
    values = {
        "PROMOTE_REGISTRY": env["CI_REGISTRY"],
        "PROMOTE_IMAGE_PATH": image_path,
        "PROMOTE_STAGED_REF": f"{image_path}@{scanned}",
        "PROMOTE_STAGED_DIGEST": scanned,
        "PROMOTE_PUBLISHED_TAG": commit,
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: audit and write reports/docker-promote.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(
            repo_root, dict(os.environ), repo_root / "reports" / "docker-promote.env"
        )
    except ContractError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
