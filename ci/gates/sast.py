"""Preparation for the SAST gate (design D1, D2): validate every input and
write the contract dotenv consumed by the ci/run-sast.sh wrapper.

Fails closed, naming what is missing or malformed, before any tool runs.
The rule set itself is built by ci/semgrep-rules.sh where the tool runs
(inside the semgrep image and under the local mise environment); the
preparation validates the rules configuration that drives it.
"""

import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    ContractError,
    require_git_sha,
    resolve_baseline,
    write_contract,
)

_RULES_CONFIG = Path("ci") / "semgrep-rules.list"
_IMAGE_RULES = Path("ci") / "semgrep" / "pipeline-images.yml"

_BLOCKING_VALUES = ("true", "false")
_LIST_ENTRY = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)")

# The fixed part of the Semgrep invocation that does not depend on the
# generated rule set the wrapper inserts: the committed repository rules,
# the offline metrics, the SARIF report (the evidence layout is frozen) and
# the documentation exclusion (prose produces false positives).
_BASE_ARGS = (
    "--config ci/semgrep/pipeline-images.yml --metrics=off"
    " --no-rewrite-rule-ids --sarif --output reports/semgrep.sarif --exclude *.md"
)


def _require_rules_config(path: Path) -> None:
    """Validate the Semgrep rules configuration, naming the failing entry."""
    if not path.is_file():
        raise ContractError(f"missing rules configuration: {path}")
    entries: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        match = _LIST_ENTRY.match(line)
        if match is None:
            raise ContractError(f"malformed entry in {path}: '{line}'")
        entries[match.group(1)] = match.group(2).strip().strip('"')
    repo = entries.get("SEMGREP_RULES_REPO", "")
    if not repo.startswith("https://"):
        raise ContractError(
            f"malformed SEMGREP_RULES_REPO in {path}: '{repo}' (expected an https:// URL)"
        )
    sha = entries.get("SEMGREP_RULES_SHA", "")
    if sha:
        require_git_sha("SEMGREP_RULES_SHA", sha)
    if not entries.get("SEMGREP_RULES_GROUPS"):
        raise ContractError(f"missing SEMGREP_RULES_GROUPS in {path}")
    if not entries.get("SEMGREP_RULES_TECHNOLOGIES"):
        raise ContractError(f"missing SEMGREP_RULES_TECHNOLOGIES in {path}")


def prepare(
    repo_root: Path,
    env: Mapping[str, str],
    contract_path: Path,
    paths: tuple[str, ...] = (),
) -> dict[str, str]:
    """Validate the SAST inputs and write the contract; return its values.

    Raises ContractError naming the offending input when SAST_BLOCKING is
    not a boolean, BASELINE_COMMIT is set but not a git object id, a
    repository rule file or the rules configuration is missing or malformed,
    or a scan target contains whitespace (it could not survive the
    contract's single-line encoding as one argv token).
    """
    blocking = env.get("SAST_BLOCKING", "true")
    if blocking not in _BLOCKING_VALUES:
        raise ContractError(
            f"invalid SAST_BLOCKING value: '{blocking}' (expected true or false)"
        )
    resolved = resolve_baseline("BASELINE_COMMIT", env.get("BASELINE_COMMIT", ""))
    image_rules = repo_root / _IMAGE_RULES
    if not image_rules.is_file() or image_rules.stat().st_size == 0:
        raise ContractError(f"missing or empty repository rule file: {_IMAGE_RULES}")
    _require_rules_config(repo_root / _RULES_CONFIG)
    args = _BASE_ARGS.split()
    if blocking != "false":
        args.append("--error")
    if resolved is not None:
        args += ["--baseline-commit", resolved]
    for target in paths:
        if any(ch.isspace() for ch in target):
            raise ContractError(
                "a scan target cannot become a single tool argument:"
                f" '{target}'"
            )
    args.extend(paths if paths else ".")
    values = {
        "SAST_BLOCKING": blocking,
        "SAST_SCAN_ARGS": " ".join(args),
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/sast.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(repo_root, dict(os.environ), repo_root / "reports" / "sast.env")
    except ContractError as error:
        print(f"sast: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
