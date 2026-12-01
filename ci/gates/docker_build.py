"""Preparation for the image build gate (design D1, D2, D5): validate every
input, compose the staging reference, and write the contract dotenv
consumed by the ci/run-docker-build.sh wrapper.

Fails closed, naming what is missing, before anything is built. The registry
credentials are validated here and reach buildah through the job environment
only (standard input for the password); they never enter a contract.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import ContractError, write_contract

_REQUIRED_ENV = (
    "CI_REGISTRY",
    "CI_REGISTRY_IMAGE",
    "CI_REGISTRY_USER",
    "CI_REGISTRY_PASSWORD",
)


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the build inputs and write the contract; return its values.

    Raises ContractError naming the offending input when a registry variable
    is missing (nothing is built in that case) or the Dockerfile is absent
    from the repository root. The credentials are validated but never enter
    the contract; the staging reference is composed here so the wrapper
    holds no composition of its own.
    """
    for name in _REQUIRED_ENV:
        if not env.get(name):
            raise ContractError(
                f"{name} is not set"
                + {
                    "CI_REGISTRY": " (the pipeline provides the registry address)",
                    "CI_REGISTRY_IMAGE": " (the pipeline provides the registry image path)",
                    "CI_REGISTRY_USER": " (the pipeline provides the per-job registry user)",
                    "CI_REGISTRY_PASSWORD": " (the pipeline provides the per-job registry password)",
                }[name]
            )
    if not (repo_root / "Dockerfile").is_file():
        raise ContractError(
            f"no Dockerfile at the repository root ('{repo_root / 'Dockerfile'}')"
        )
    values = {
        "BUILD_REGISTRY": env["CI_REGISTRY"],
        "BUILD_STAGING_REF": f"{env['CI_REGISTRY_IMAGE']}:staging",
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/docker-build.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(
            repo_root, dict(os.environ), repo_root / "reports" / "docker-build.env"
        )
    except ContractError as error:
        print(f"build: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
