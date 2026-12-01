"""Preparation for the container scan gate (design D1, D2, D4): validate
every input, compute the three per-pass argv keys, and write the contract
dotenv consumed by the ci/run-container-scan.sh wrapper.

Fails closed, naming what is missing, before any tool runs. The scanned
target is the immutable identity the build contract recorded — the registry
image path plus the sha256 digest the registry retained — never a rebuilt
image and never a tag; it is embedded in every pass's argv. The registry
credentials are validated here and reach the scanner through the job
environment only; they never enter a contract.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import ContractError, require_sha256_digest, write_contract

_IGNORE_FILE = Path(".trivyignore")

_KNOWN_SEVERITIES = ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
_DEFAULT_BLOCKING = "CRITICAL,HIGH"


def _require_database(env: Mapping[str, str]) -> None:
    cache_dir = env.get("TRIVY_CACHE_DIR", "")
    if not cache_dir:
        raise ContractError("TRIVY_CACHE_DIR is not set (the vuln-db job sets it)")
    db_dir = Path(cache_dir) / "db"
    if not db_dir.is_dir() or not any(db_dir.iterdir()):
        raise ContractError(
            f"no vulnerability database in '{db_dir}'"
            " (vuln-db must prefetch it first)"
        )


def _require_ignore_file(repo_root: Path) -> Path:
    path = repo_root / _IGNORE_FILE
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ContractError(f"trivy: missing or unreadable ignore file '{path}'")
    return path


def _blocking_severity(env: Mapping[str, str]) -> str:
    raw = env.get("TRIVY_BLOCKING_SEVERITY", _DEFAULT_BLOCKING)
    tokens = [token.strip() for token in raw.split(",") if token.strip()]
    if not tokens:
        raise ContractError(f"malformed TRIVY_BLOCKING_SEVERITY: '{raw}'")
    for token in tokens:
        if token not in _KNOWN_SEVERITIES:
            raise ContractError(
                f"malformed TRIVY_BLOCKING_SEVERITY: '{token}' in '{raw}'"
                f" (known severities: {', '.join(_KNOWN_SEVERITIES)})"
            )
    return ",".join(tokens)


def _vex_file(env: Mapping[str, str]) -> list[str]:
    vex = env.get("VEX_FILE", "")
    if vex and (not Path(vex).is_file() or not os.access(vex, os.R_OK)):
        raise ContractError(
            f"trivy: configured VEX_FILE '{vex}' does not exist or is unreadable"
        )
    return ["--vex", vex] if vex else []


def _scan_target(env: Mapping[str, str]) -> str:
    """Compose and validate the scanned identity: registry path plus digest."""
    digest = env.get("IMAGE_DIGEST", "")
    if not digest:
        raise ContractError(
            "IMAGE_DIGEST is not set (the docker-build job records it)"
        )
    require_sha256_digest("IMAGE_DIGEST", digest)
    image_path = env.get("CI_REGISTRY_IMAGE", "")
    if not image_path or any(ch.isspace() for ch in image_path):
        raise ContractError(
            "CI_REGISTRY_IMAGE is not set or malformed"
            " (the pipeline provides the registry image path)"
        )
    return f"{image_path}@{digest}"


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the container scan inputs and write the contract.

    Raises ContractError naming the offending input when the recorded digest
    is missing or is not a sha256 identity, the registry image path or the
    per-job credentials are missing, the prefetched database is absent, the
    committed ignore file is missing or unreadable, or the configured
    VEX_FILE does not exist.
    """
    target = _scan_target(env)
    for name in ("CI_REGISTRY_USER", "CI_REGISTRY_PASSWORD"):
        if not env.get(name):
            raise ContractError(
                f"{name} is not set (the pipeline provides the per-job registry"
                " credentials; they reach the scanner through the job"
                " environment, never a contract)"
            )
    _require_database(env)
    cache_dir = env["TRIVY_CACHE_DIR"]
    ignore = _require_ignore_file(repo_root)
    severity = _blocking_severity(env)
    vex = _vex_file(env)
    # The scanned identity is embedded in every pass: the wrapper holds no
    # composition of its own. The credentials never enter the argv — the
    # wrapper plumbs them into the scanner's environment per call.
    shared = (
        "image",
        target,
        "--scanners",
        "vuln",
        "--ignorefile",
        str(ignore),
        "--cache-dir",
        cache_dir,
        "--skip-db-update",
        *vex,
    )
    values = {
        # The verdict pass carries the severity filter and the blocking
        # exit-code flag and nothing else extra; its stdout is discarded.
        "IMAGE_VERDICT_ARGS": " ".join(
            [*shared, "--severity", severity, "--exit-code", "1"]
        ),
        "IMAGE_JSON_ARGS": " ".join(
            [*shared, "--format", "json", "--output", "reports/trivy-image.json"]
        ),
        "IMAGE_SARIF_ARGS": " ".join(
            [*shared, "--format", "sarif", "--output", "reports/trivy-image.sarif"]
        ),
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/container-scan.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(
            repo_root, dict(os.environ), repo_root / "reports" / "container-scan.env"
        )
    except ContractError as error:
        print(f"container-scan: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
