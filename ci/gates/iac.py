"""Preparation for the IaC gate (design D1, D2, D4): validate every input,
compute the three per-pass argv keys, and write the contract dotenv
consumed by the ci/run-iac.sh wrapper.

Fails closed, naming what is missing, before any tool runs: the committed
ignore file and the blocking severities. The configuration scan needs no
vulnerability database, declares no cache, and adjudicates no vulnerabilities
— VEX is not an input (it stays with the grype gates). Every policy default
(the blocking severities, the skip directories, the documentation skip) is
computed here — the wrapper holds none.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import ContractError, require_blocking_severities, write_contract

_IGNORE_FILE = Path(".trivyignore")

# Shared with the SCA gate: directories that are never repository source.
_SKIP_DIRS = (
    ".git,node_modules,.pnpm-store,.trivycache,.semgrep-cache*,dist,coverage,reports"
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
    ignore = _require_ignore_file(repo_root)
    severity = _blocking_severity(env)
    shared = (
        "config",
        # Documentation is excluded like the SAST gate: prose produces
        # false positives. The glob token requires the wrapper's `set -f`.
        "--skip-files",
        "*.md",
        "--skip-dirs",
        _SKIP_DIRS,
        "--ignorefile",
        str(ignore),
    )
    values = {
        # The verdict pass carries the severity filter and the blocking
        # exit-code flag and nothing else extra; its stdout is discarded.
        "IAC_VERDICT_ARGS": " ".join([*shared, "--severity", severity, "--exit-code", "1", "."]),
        "IAC_JSON_ARGS": " ".join(
            [*shared, "--format", "json", "--output", "reports/trivy-iac.json", "."]
        ),
        "IAC_SARIF_ARGS": " ".join(
            [*shared, "--format", "sarif", "--output", "reports/trivy-iac.sarif", "."]
        ),
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/iac.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(repo_root, dict(os.environ), repo_root / "reports" / "iac.env")
    except ContractError as error:
        print(f"iac: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
