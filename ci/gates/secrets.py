"""Preparation for the secrets gate (design D1, D2): validate every input,
compute the complete tool argv, and write the contract dotenv consumed by
the ci/run-secrets.sh wrapper.

Fails closed, naming what is missing or malformed, before any tool runs.
The scan scope (the committed .kingfisherignore) is validated and turned
into the argv's --exclude arguments here; a missing, unreadable, or
entry-free scope file is an error, never an unfiltered scan, and an entry
that cannot be a single argument (it contains whitespace) fails the
preparation naming it.
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import ContractError, resolve_baseline, write_contract

_IGNORE_FILE = Path(".kingfisherignore")

_BLOCKING_VALUES = ("true", "false")

# The fixed part of the Kingfisher invocation: the scan target, the offline
# mode and the SARIF report (the evidence layout is frozen). The computed
# part follows: one --exclude per scope entry, then the scope flags.
_BASE_ARGS = "scan . --no-validate --format sarif --output reports/kingfisher.sarif"


def _ignore_entries(path: Path) -> list[str]:
    """Return the scope file's entries, each fit to become one argument.

    Raises ContractError when the file is missing or unreadable, lists no
    path, or carries an entry containing whitespace (it could not survive
    the contract's single-line encoding as one argv token).
    """
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ContractError(f"missing or unreadable scan scope file '{path}'")
    entries = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if not entries:
        raise ContractError(f"'{path}' lists no path to exclude")
    for entry in entries:
        if any(ch.isspace() for ch in entry):
            raise ContractError(
                f"'{path}' carries an entry that cannot become a single"
                f" tool argument: '{entry}'"
            )
    return entries


def prepare(
    repo_root: Path,
    env: Mapping[str, str],
    contract_path: Path,
    staged: bool = False,
) -> dict[str, str]:
    """Validate the secrets inputs and write the contract; return its values.

    Raises ContractError naming the offending input when the scan scope file
    is missing, unreadable, entry-free, or carries an unencodable entry,
    when SECRETS_BLOCKING is not a boolean, when BASELINE_COMMIT is set but
    not a git object id, or when the staged scope and a baseline are
    requested together (their combination has an undefined scan scope).
    """
    baseline = env.get("BASELINE_COMMIT", "")
    if staged and baseline.strip():
        raise ContractError(
            "--staged and BASELINE_COMMIT are mutually exclusive"
            " (the combined scan scope would be undefined)"
        )
    resolved = resolve_baseline("BASELINE_COMMIT", baseline)
    entries = _ignore_entries(repo_root / _IGNORE_FILE)
    blocking = env.get("SECRETS_BLOCKING", "true")
    if blocking not in _BLOCKING_VALUES:
        raise ContractError(
            f"invalid SECRETS_BLOCKING value: '{blocking}' (expected true or false)"
        )
    args = _BASE_ARGS.split()
    for entry in entries:
        args += ["--exclude", entry]
    if staged:
        args.append("--staged")
    elif resolved is not None:
        args += ["--since-commit", resolved]
    values = {
        "SECRETS_BLOCKING": blocking,
        "SECRETS_SCAN_ARGS": " ".join(args),
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/secrets.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(repo_root, dict(os.environ), repo_root / "reports" / "secrets.env")
    except ContractError as error:
        print(f"secrets: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
