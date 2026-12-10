"""The GitHub contract loader (design D4, add-github-actions-check-pipeline):
provider plumbing that turns a preparation's dotenv contract into job
environment variables through $GITHUB_ENV.

GitLab injects a preparation's dotenv report natively; GitHub's equivalent is
$GITHUB_ENV, so the loader appends the contract's single-line KEY=VALUE lines
verbatim — the platform parses that file as data. The contract is never
sourced or evaluated, and the loader fails closed, naming what is wrong,
before anything is appended. Hermetic by construction: $GITHUB_ENV is pointed
at a temp file and the loader runs as a subprocess.
"""

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]
LOADER = REPO_ROOT / ".github" / "scripts" / "load-contract.sh"


def _run_loader(
    contract: Path, github_env: Path | None
) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "GITHUB_ENV"}
    if github_env is not None:
        env["GITHUB_ENV"] = str(github_env)
    return subprocess.run(
        [str(LOADER), str(contract)],
        env=env,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _contract(tmp_path: Path, content: str) -> Path:
    contract = tmp_path / "secrets.env"
    contract.write_text(content, encoding="utf-8")
    return contract


def _github_env(tmp_path: Path) -> Path:
    github_env = tmp_path / "github_env"
    github_env.write_text("PREEXISTING=1\n", encoding="utf-8")
    return github_env


# --- the happy path: verbatim data transport ---------------------------------


def test_a_valid_contract_is_appended_verbatim(tmp_path: Path) -> None:
    """Every KEY=VALUE line lands in $GITHUB_ENV exactly as written — no
    shell transformation of any value (quotes, expansions, globs, separators
    pass through untouched) — and pre-existing content is kept."""
    contract = _contract(
        tmp_path,
        "SECRETS_SCAN_ARGS=--foo 'bar' a*b `cmd` $(cmd) ; rm -rf /\n"
        'IAC_VERDICT_ARGS=--severity-filter=HIGH,CRITICAL "$HOME"\n'
        "EMPTY=\n",
    )
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode == 0, result.stderr
    assert github_env.read_text(encoding="utf-8") == (
        "PREEXISTING=1\n"
        "SECRETS_SCAN_ARGS=--foo 'bar' a*b `cmd` $(cmd) ; rm -rf /\n"
        'IAC_VERDICT_ARGS=--severity-filter=HIGH,CRITICAL "$HOME"\n'
        "EMPTY=\n"
    )


def test_values_are_never_sourced_or_evaluated(tmp_path: Path) -> None:
    """The file is data: a command substitution inside a value is appended as
    text, never executed."""
    marker = tmp_path / "marker"
    content = (
        f"VALUE=$(touch {marker})\n"
        f"SECOND=`touch {marker}`\n"
        f'THIRD="$(touch {marker})"\n'
    )
    contract = _contract(tmp_path, content)
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode == 0, result.stderr
    assert not marker.exists(), "the contract's values were executed as shell"
    assert github_env.read_text(encoding="utf-8") == (
        "PREEXISTING=1\n" + content
    )


def test_a_contract_without_a_trailing_newline_is_appended_whole(
    tmp_path: Path,
) -> None:
    contract = _contract(tmp_path, "LAST=1")
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode == 0, result.stderr
    assert github_env.read_text(encoding="utf-8") == "PREEXISTING=1\nLAST=1\n"


def test_an_empty_contract_appends_nothing(tmp_path: Path) -> None:
    contract = _contract(tmp_path, "")
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode == 0, result.stderr
    assert github_env.read_text(encoding="utf-8") == "PREEXISTING=1\n"


# --- fail-closed paths --------------------------------------------------------


def test_a_missing_contract_fails_closed_naming_the_artifact(
    tmp_path: Path,
) -> None:
    github_env = _github_env(tmp_path)

    result = _run_loader(tmp_path / "absent.env", github_env)

    assert result.returncode != 0
    assert "absent.env" in result.stderr
    assert github_env.read_text(encoding="utf-8") == "PREEXISTING=1\n"


def test_a_line_without_equals_fails_closed_naming_the_line(
    tmp_path: Path,
) -> None:
    contract = _contract(tmp_path, "not a pair\n")
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode != 0
    assert "not a pair" in result.stderr
    assert github_env.read_text(encoding="utf-8") == "PREEXISTING=1\n"


def test_a_value_with_a_line_break_fails_closed_naming_the_key(
    tmp_path: Path,
) -> None:
    """A continuation line means the previous key's value would span lines —
    the contract writer refuses those (ci/common/gates/contracts.py), so the loader
    refuses them too, naming the key."""
    contract = _contract(
        tmp_path,
        "GOOD=1\n"
        "SECRETS_SCAN_ARGS=--scope-file scan.txt\n"
        "  --mode staged\n",
    )
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode != 0
    assert "SECRETS_SCAN_ARGS" in result.stderr
    assert github_env.read_text(encoding="utf-8") == "PREEXISTING=1\n"


def test_a_malformed_key_fails_closed_naming_the_line(tmp_path: Path) -> None:
    """A contract key becomes a job variable: anything that is not a valid
    environment-variable name is refused."""
    contract = _contract(tmp_path, "1BAD=x\n")
    github_env = _github_env(tmp_path)

    result = _run_loader(contract, github_env)

    assert result.returncode != 0
    assert "1BAD" in result.stderr
    assert github_env.read_text(encoding="utf-8") == "PREEXISTING=1\n"


def test_an_unset_github_env_fails_closed(tmp_path: Path) -> None:
    contract = _contract(tmp_path, "KEY=value\n")

    result = _run_loader(contract, None)

    assert result.returncode != 0
    assert "GITHUB_ENV" in result.stderr


# --- the loader holds no policy -----------------------------------------------


def test_the_loader_source_carries_no_gate_policy_or_tool() -> None:
    """Provider plumbing only: no tool flag, severity threshold, blocking
    token, tool name, or evaluation of the file's content."""
    source = LOADER.read_text(encoding="utf-8")
    for token in ("--fail-on", "--severity", "--exit-code", "--hard-fail-on"):
        assert token not in source, f"gate policy token in the loader: {token}"
    for tool in ("kingfisher", "trivy", "grype", "semgrep"):
        assert tool not in source.lower(), f"tool name in the loader: {tool}"
    assert not re.search(r"\beval\b", source), (
        "the loader must never evaluate the contract"
    )
