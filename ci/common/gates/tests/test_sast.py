"""The SAST gate: preparation, execution wrapper, and the local entry.

Hermetic by construction: semgrep and the rules fetcher are stubbed on PATH
and the gate runs against sandbox repositories, never the network. The
preparation is the orchestrator: it validates every input and computes the
complete tool argv (SAST_SCAN_ARGS); the wrapper builds the rule set, word-
splits that argv, and runs the tool — no validation of its own.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from gates import contracts, sast

REPO_ROOT = Path(__file__).resolve().parents[4]

_GATE_MODULES = (
    "__init__.py",
    "contracts.py",
    "sast.py",
    "semgrep_rules.py",
    "local.py",
)

_VALID_RULES_LIST = (
    "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
    "SEMGREP_RULES_SHA=" + "b" * 40 + "\n"
    "SEMGREP_RULES_SHA256=" + "c" * 64 + "\n"
    'SEMGREP_RULES_GROUPS="javascript typescript"\n'
    'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n'
)

_REPO_RULE_ARGS = (
    "--config ci/common/semgrep/pipeline-images.yml --metrics=off"
    " --no-rewrite-rule-ids --sarif --output reports/semgrep.sarif"
    " --exclude *.md"
)

_SEMGREP_STUB = """\
#!/bin/sh
{
  printf 'blocking=%s\\n' "${SAST_BLOCKING-}"
  for arg do
    printf '%s\\n' "$arg"
  done
} >> "$SEMGREP_LOG"
exit "${SEMGREP_STUB_EXIT:-0}"
"""

_RULES_STUB = """\
#!/bin/sh
if [ "${RULES_STUB_EXIT:-0}" != 0 ]; then
  echo "rules: stub failure" >&2
  exit "$RULES_STUB_EXIT"
fi
printf '%s\\n' "$SEMGREP_RULES_STUB_PATH"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    """A minimal repository carrying the real gate code and stubbed tools."""
    root = tmp_path / "repo"
    (root / "ci" / "common" / "gates").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "ci" / "common" / "semgrep").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "src").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "common" / "gates" / module, root / "ci" / "common" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-sast.sh", root / "ci" / "common" / "wrappers" / "run-sast.sh")
    rules_stub = root / "ci" / "common" / "semgrep" / "semgrep-rules.sh"
    rules_stub.write_text(_RULES_STUB, encoding="utf-8")
    rules_stub.chmod(0o755)
    (root / "ci" / "common" / "semgrep" / "pipeline-images.yml").write_text(
        "rules: []\n", encoding="utf-8"
    )
    (root / "ci" / "common" / "semgrep" / "semgrep-rules.list").write_text(_VALID_RULES_LIST, encoding="utf-8")
    (root / "rules.json").write_text('{"rules": []}\n', encoding="utf-8")
    semgrep = root / "bin" / "semgrep"
    semgrep.write_text(_SEMGREP_STUB, encoding="utf-8")
    semgrep.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci" / "common"),
        "SEMGREP_LOG": str(sandbox / "semgrep-argv.log"),
        "SEMGREP_RULES_STUB_PATH": str(sandbox / "rules.json"),
    }
    env.update(extra)
    return env


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "semgrep-argv.log").read_text(encoding="utf-8").splitlines()


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox, **env_extra)
    # The real preparation writes the contract the wrapper consumes.
    contract = sast.prepare(sandbox, env, sandbox / "reports" / "sast.env")
    env.update(contract)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sast.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _run_local(sandbox: Path, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", "-m", "gates.local", "sast", *args],
        env=_gate_env(sandbox, **env_extra),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


# --- preparation: the computed argv ------------------------------------------


def test_prepare_computes_the_default_argv_from_the_real_repository(
    tmp_path: Path,
) -> None:
    contract_path = tmp_path / "sast.env"
    values = sast.prepare(REPO_ROOT, {}, contract_path)
    assert values == {
        "SAST_BLOCKING": "true",
        "SAST_SCAN_ARGS": f"{_REPO_RULE_ARGS} --error .",
    }
    assert contract_path.read_text(encoding="utf-8") == (
        f"SAST_BLOCKING=true\nSAST_SCAN_ARGS={_REPO_RULE_ARGS} --error .\n"
    )


def test_prepare_carries_a_false_blocking_value(sandbox: Path, tmp_path: Path) -> None:
    contract_path = tmp_path / "sast.env"
    values = sast.prepare(sandbox, {"SAST_BLOCKING": "false"}, contract_path)
    assert "--error" not in values["SAST_SCAN_ARGS"]


def test_prepare_adds_the_error_flag_when_blocking(
    sandbox: Path, tmp_path: Path
) -> None:
    values = sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert values["SAST_SCAN_ARGS"].endswith("--error .")
    assert "--error" in values["SAST_SCAN_ARGS"]


def test_prepare_adds_the_baseline_flag_when_one_resolves(
    sandbox: Path, tmp_path: Path
) -> None:
    baseline = "a" * 40
    values = sast.prepare(
        sandbox, {"BASELINE_COMMIT": baseline}, tmp_path / "sast.env"
    )
    assert f"--baseline-commit {baseline}" in values["SAST_SCAN_ARGS"]


def test_prepare_treats_an_all_zero_baseline_as_absent(
    sandbox: Path, tmp_path: Path
) -> None:
    values = sast.prepare(
        sandbox, {"BASELINE_COMMIT": "0" * 40}, tmp_path / "sast.env"
    )
    assert "--baseline-commit" not in values["SAST_SCAN_ARGS"]


def test_prepare_defaults_the_targets_to_the_whole_tree(
    sandbox: Path, tmp_path: Path
) -> None:
    values = sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert values["SAST_SCAN_ARGS"].endswith(" .")


def test_prepare_carries_the_staged_paths_as_targets(
    sandbox: Path, tmp_path: Path
) -> None:
    values = sast.prepare(
        sandbox, {}, tmp_path / "sast.env", paths=("src", "changed.ts")
    )
    assert values["SAST_SCAN_ARGS"].endswith("--error src changed.ts")


def test_prepare_rejects_a_target_containing_whitespace(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {}, tmp_path / "sast.env", paths=("src/old file.ts",))
    assert "src/old file.ts" in str(raised.value)
    assert not (tmp_path / "sast.env").exists()


# --- preparation: fail-closed inputs -----------------------------------------


def test_prepare_rejects_an_invalid_blocking_value_naming_it(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {"SAST_BLOCKING": "maybe"}, tmp_path / "sast.env")
    assert "SAST_BLOCKING" in str(raised.value)
    assert not (tmp_path / "sast.env").exists()


def test_prepare_rejects_a_malformed_baseline_naming_it(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(
            sandbox, {"BASELINE_COMMIT": "not a sha"}, tmp_path / "sast.env"
        )
    assert "BASELINE_COMMIT" in str(raised.value)


def test_prepare_fails_closed_on_a_missing_repository_rule_file(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "ci" / "common" / "semgrep" / "pipeline-images.yml").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert "pipeline-images.yml" in str(raised.value)


def test_prepare_fails_closed_on_a_missing_rules_config(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "ci" / "common" / "semgrep" / "semgrep-rules.list").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert "semgrep-rules.list" in str(raised.value)


def test_prepare_fails_closed_on_a_missing_rules_sha(
    sandbox: Path, tmp_path: Path
) -> None:
    """The pin is mandatory (design D3 of the degrease change): the
    preparation fails through the loader's message — one owner parses the
    rules configuration, the preparation delegates."""
    (sandbox / "ci" / "common" / "semgrep" / "semgrep-rules.list").write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        'SEMGREP_RULES_GROUPS="javascript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs"\n',
        encoding="utf-8",
    )
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert "SEMGREP_RULES_SHA" in str(raised.value)
    assert not (tmp_path / "sast.env").exists()


def test_prepare_rejects_a_malformed_rules_sha_naming_the_entry(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "ci" / "common" / "semgrep" / "semgrep-rules.list").write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        "SEMGREP_RULES_SHA=zzz\n"
        'SEMGREP_RULES_GROUPS="javascript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs"\n',
        encoding="utf-8",
    )
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert "SEMGREP_RULES_SHA" in str(raised.value)


def test_prepare_rejects_a_non_https_rules_repo_naming_the_entry(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "ci" / "common" / "semgrep" / "semgrep-rules.list").write_text(
        "SEMGREP_RULES_REPO=git://example.com/rules\n"
        "SEMGREP_RULES_SHA=" + "b" * 40 + "\n"
        'SEMGREP_RULES_GROUPS="javascript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs"\n',
        encoding="utf-8",
    )
    with pytest.raises(contracts.ContractError) as raised:
        sast.prepare(sandbox, {}, tmp_path / "sast.env")
    assert "SEMGREP_RULES_REPO" in str(raised.value)


# --- wrapper: builds the rules, consumes the computed argv -------------------


def test_wrapper_runs_the_computed_argv_with_the_built_rules(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = _argv_log(sandbox)
    assert argv[0] == "blocking=true"
    assert str(sandbox / "rules.json") in argv
    assert "--exclude" in argv and "*.md" in argv
    assert "--error" in argv
    assert argv[-1] == "."


def test_wrapper_omits_error_when_not_blocking(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, SAST_BLOCKING="false")
    assert result.returncode == 0, result.stderr
    assert "--error" not in _argv_log(sandbox)


def test_wrapper_passes_the_baseline_from_the_computed_argv(sandbox: Path) -> None:
    baseline = "a" * 40
    result = _run_wrapper(sandbox, BASELINE_COMMIT=baseline)
    assert result.returncode == 0, result.stderr
    argv = _argv_log(sandbox)
    assert "--baseline-commit" in argv
    assert baseline in argv


def test_wrapper_propagates_the_tool_verdict(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, SEMGREP_STUB_EXIT="1")
    assert result.returncode == 1


def test_wrapper_fails_closed_when_the_rule_set_cannot_be_built(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, RULES_STUB_EXIT="1")
    assert result.returncode == 1
    assert "sast: cannot build the rule set" in result.stderr


def test_wrapper_holds_no_validation_of_its_own(sandbox: Path) -> None:
    # The preparation is bypassed (a missing rule file fails there, naming
    # it): the wrapper must not grow a second copy of that check — the tool
    # receives exactly the argv the caller hands it.
    (sandbox / "ci" / "common" / "semgrep" / "pipeline-images.yml").unlink()
    env = _gate_env(sandbox)
    env["SAST_BLOCKING"] = "true"
    env["SAST_SCAN_ARGS"] = f"{_REPO_RULE_ARGS} ."
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sast.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_wrapper_needs_semgrep_on_path(sandbox: Path) -> None:
    env = _gate_env(sandbox)
    contract = sast.prepare(sandbox, env, sandbox / "reports" / "sast.env")
    env.update(contract)
    env["PATH"] = "/usr/bin:/bin"
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sast.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "semgrep" in result.stderr


# --- local entry ---------------------------------------------------------------


def test_local_entry_chains_preparation_tool_and_verdict(sandbox: Path) -> None:
    result = _run_local(sandbox, "src")
    assert result.returncode == 0, result.stderr
    # The preparation ran and wrote the contract the tool consumed.
    assert (sandbox / "reports" / "sast.env").read_text(encoding="utf-8") == (
        f"SAST_BLOCKING=true\nSAST_SCAN_ARGS={_REPO_RULE_ARGS} --error src\n"
    )
    argv = _argv_log(sandbox)
    assert "blocking=true" in argv
    assert argv[-1] == "src"


def test_local_entry_fails_on_a_finding_sample(sandbox: Path) -> None:
    result = _run_local(sandbox, "src", SEMGREP_STUB_EXIT="1")
    assert result.returncode == 1


def test_local_entry_rejects_an_unknown_gate(sandbox: Path) -> None:
    result = subprocess.run(
        ["python3", "-m", "gates.local", "nope"],
        env=_gate_env(sandbox),
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "unknown gate" in result.stderr


# --- local entry: staged prose stays out of the hook scan (design D8) ---------
# Measured on the pinned Semgrep: exclusions apply only during target
# discovery, so a staged path passed explicitly is scanned even when the
# gate's argv declares it out of scope (`--exclude *.md`). The local entry
# is the only caller that passes paths: it drops prose before the
# preparation computes the targets.


def test_local_entry_skips_a_fully_prose_staged_set(sandbox: Path) -> None:
    """A staged set whose paths are all prose: nothing scannable remains —
    the entry exits 0 naming it, and the tool never runs."""
    (sandbox / "NOTES.md").write_text("# prose\n", encoding="utf-8")
    result = _run_local(sandbox, "NOTES.md")
    assert result.returncode == 0, result.stderr
    assert "nothing scannable was staged" in result.stdout + result.stderr
    assert not (sandbox / "semgrep-argv.log").exists()


def test_local_entry_passes_only_the_scannable_staged_paths(sandbox: Path) -> None:
    """A mixed staged set: the prose paths are dropped before the targets
    are computed, so the tool receives exactly the scannable paths."""
    (sandbox / "NOTES.md").write_text("# prose\n", encoding="utf-8")
    result = _run_local(sandbox, "src", "NOTES.md", "extra.ts")
    assert result.returncode == 0, result.stderr
    contract = (sandbox / "reports" / "sast.env").read_text(encoding="utf-8")
    assert "--error src extra.ts" in contract
    assert "NOTES.md" not in contract
    argv = _argv_log(sandbox)
    assert argv[-2:] == ["src", "extra.ts"]
    assert "NOTES.md" not in argv


def test_local_entry_without_paths_scans_the_whole_tree(sandbox: Path) -> None:
    """A call with no paths (the CI shape) still scans the whole tree: the
    prose filter is the hook entry's, never the preparation's."""
    result = _run_local(sandbox)
    assert result.returncode == 0, result.stderr
    contract = (sandbox / "reports" / "sast.env").read_text(encoding="utf-8")
    assert contract.endswith(" .\n")
    assert _argv_log(sandbox)[-1] == "."


def test_local_entry_prose_carrying_the_bare_install_form_never_reaches_the_tool(
    sandbox: Path,
) -> None:
    """The deliberately bad sample observed live: staged prose carrying the
    lockfile rule's bare-install form blocked the commit through the hook
    entry. The prose is filtered before the scan target is computed, so it
    never reaches the tool."""
    (sandbox / "NOTES.md").write_text(
        "# captured prose\n\nInstall it with: npm install left-pad\n",
        encoding="utf-8",
    )
    result = _run_local(sandbox, "NOTES.md")
    assert result.returncode == 0, result.stderr
    assert not (sandbox / "semgrep-argv.log").exists()
