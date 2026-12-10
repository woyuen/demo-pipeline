"""Preparation for the IaC gate (design D1, D2, D4): validate every input,
compute the three per-pass argv keys, and write the contract dotenv
consumed by the ci/common/wrappers/run-iac.sh wrapper.

Fails closed, naming what is missing, before any tool runs: the committed
ignore file and the blocking severities. The configuration scan needs no
vulnerability database, declares no cache, and adjudicates no vulnerabilities
— VEX is not an input (it stays with the grype gates). Every policy default
(the blocking severities, the skip directories, the documentation skip) is
computed here — the wrapper holds none.
"""

import os
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    ContractError,
    require_blocking_severities,
    run_preparation,
    write_contract,
)

_IGNORE_FILE = Path(".trivyignore")

# Shared with the SCA gate: directories that are never repository source.
# The tuple is one entry per directory; the computed argv joins it back
# into Trivy's single comma-separated --skip-dirs value, byte-identically.
_SKIP_DIRS = (
    ".git",
    "node_modules",
    ".pnpm-store",
    ".trivycache",
    "ci/cache/semgrep-cache*",
    "dist",
    "coverage",
    "reports",
)


def _require_ignore_file(repo_root: Path) -> Path:
    path = repo_root / _IGNORE_FILE
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ContractError(f"trivy: missing or unreadable ignore file '{path}'")
    return path


def _blocking_severity(env: Mapping[str, str]) -> str:
    tokens = require_blocking_severities(env)
    return ",".join(tokens)


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the IaC inputs and write the contract; return its values.

    Raises ContractError naming the offending input when the committed
    ignore file is missing or unreadable, or the blocking severity list
    carries an unknown severity.
    """
    # The validation stays fail-closed: the preparation names the missing
    # ignore file before anything runs.
    _require_ignore_file(repo_root)
    severity = _blocking_severity(env)
    shared = (
        "config",
        # Documentation is excluded like the SAST gate: prose produces
        # false positives. The glob token requires the wrapper's `set -f`.
        "--skip-files",
        "*.md",
        "--skip-dirs",
        ",".join(_SKIP_DIRS),
        # The ignore file is validated absolute at preparation time but
        # carried repo-relative: the runtime-invocation shape mounts the
        # workspace at a different root inside the tool container
        # (measured 2026-12-10 — an absolute preparation-time path died
        # with 'ignore file not found'), and every hosting form runs the
        # tool from the repository root.
        "--ignorefile",
        _IGNORE_FILE.name,
    )
    values = {
        # The verdict pass carries the severity filter and the blocking
        # exit-code flag and nothing else extra; its stdout is discarded.
        "IAC_VERDICT_ARGS": " ".join([*shared, "--severity", severity, "--exit-code", "1", "."]),
        "IAC_SARIF_ARGS": " ".join(
            [*shared, "--format", "sarif", "--output", "reports/trivy-iac.sarif", "."]
        ),
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/iac.env."""
    return run_preparation("iac", prepare)


if __name__ == "__main__":
    raise SystemExit(main())
