"""Preparation for the SAST gate (design D1, D2): validate every input and
write the contract dotenv consumed by the ci/common/wrappers/run-sast.sh wrapper.

Fails closed, naming what is missing or malformed, before any tool runs.
The rule set itself is built by ci/common/semgrep/semgrep-rules.sh where the tool runs
(inside the semgrep image and under the local mise environment); the
preparation validates the rules configuration that drives it.
"""

from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    ContractError,
    resolve_baseline,
    run_preparation,
    write_contract,
)
from gates.semgrep_rules import RulesConfig, RulesError

_RULES_CONFIG = Path("ci") / "common" / "semgrep" / "semgrep-rules.list"
_IMAGE_RULES = Path("ci") / "common" / "semgrep" / "pipeline-images.yml"

_BLOCKING_VALUES = ("true", "false")

# The fixed part of the Semgrep invocation that does not depend on the
# generated rule set the wrapper inserts: the committed repository rules,
# the offline metrics, the SARIF report (the evidence layout is frozen) and
# the documentation exclusion (prose produces false positives).
_BASE_ARGS = (
    "--config ci/common/semgrep/pipeline-images.yml --metrics=off"
    " --no-rewrite-rule-ids --sarif --output reports/semgrep.sarif --exclude *.md"
)


def _require_rules_config(path: Path) -> None:
    """Validate the Semgrep rules configuration by delegating.

    One owner parses the file (design D4 of the degrease change):
    `gates.semgrep_rules.RulesConfig.load` — whose recorded sha is
    mandatory — is the single parser/validator; this preparation maps its
    errors to ContractError, keeping the loader's message.
    """
    try:
        RulesConfig.load(path)
    except RulesError as error:
        raise ContractError(str(error)) from error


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
    return run_preparation("sast", prepare)


if __name__ == "__main__":
    raise SystemExit(main())
