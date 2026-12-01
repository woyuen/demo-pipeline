"""Preparation for the SCA gate (design D1, D2, D4): validate every input,
compute the three per-pass argv keys, and write the contract dotenv
consumed by the ci/run-sca.sh wrapper.

Fails closed, naming what is missing, before any tool runs: the prefetched
vulnerability database, the committed ignore file, the VEX input and the
blocking severities. Every policy default (the blocking severities, the
skip directories) is computed here — the wrapper holds none.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import ContractError, write_contract

_IGNORE_FILE = Path(".trivyignore")

# Severities trivy knows; anything else in the blocking list is a typo that
# would silently change the gate's threshold.
_KNOWN_SEVERITIES = ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
_DEFAULT_BLOCKING = "CRITICAL,HIGH"

# Directories that are never repository source — version control internals,
# installed dependencies and package stores, the tooling caches and generated
# outputs. One --skip-dirs argument, comma-separated.
_SKIP_DIRS = (
    ".git,node_modules,.pnpm-store,.trivycache,.semgrep-cache*,dist,coverage,reports"
)


def _require_database(env: Mapping[str, str]) -> str:
    cache_dir = env.get("TRIVY_CACHE_DIR", "")
    if not cache_dir:
        raise ContractError("TRIVY_CACHE_DIR is not set (the vuln-db job sets it)")
    db_dir = Path(cache_dir) / "db"
    if not db_dir.is_dir() or not any(db_dir.iterdir()):
        raise ContractError(
            f"no vulnerability database in '{db_dir}'"
            " (vuln-db must prefetch it first)"
        )
    return cache_dir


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


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the SCA inputs and write the contract; return its values.

    Raises ContractError naming the offending input when the prefetched
    database is absent, the committed ignore file is missing or unreadable,
    the configured VEX_FILE does not exist, or the blocking severity list
    carries an unknown severity.
    """
    cache_dir = _require_database(env)
    ignore = _require_ignore_file(repo_root)
    severity = _blocking_severity(env)
    vex = _vex_file(env)
    shared = (
        "fs",
        "--scanners",
        "vuln",
        "--ignorefile",
        str(ignore),
        "--skip-dirs",
        _SKIP_DIRS,
        "--cache-dir",
        cache_dir,
        "--skip-db-update",
        *vex,
    )
    values = {
        # The verdict pass carries the severity filter and the blocking
        # exit-code flag and nothing else extra; its stdout is discarded.
        "SCA_VERDICT_ARGS": " ".join([*shared, "--severity", severity, "--exit-code", "1", "."]),
        "SCA_JSON_ARGS": " ".join(
            [*shared, "--format", "json", "--output", "reports/trivy-sca.json", "."]
        ),
        "SCA_SARIF_ARGS": " ".join(
            [*shared, "--format", "sarif", "--output", "reports/trivy-sca.sarif", "."]
        ),
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/sca.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(repo_root, dict(os.environ), repo_root / "reports" / "sca.env")
    except ContractError as error:
        print(f"sca: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
