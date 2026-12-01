"""The supply-chain sbom mode: preparation and catalogue wrapper.

Ported from spec/supply_chain_spec.sh, hermetically: syft is a stub on PATH;
no registry, no network. A bare-tag target fails the preparation; the SBOM
documents themselves are validated by the consuming preparation (7.2).
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import contracts, supply_chain

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = (
    "__init__.py",
    "contracts.py",
    "supply_chain.py",
    "local.py",
)

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

_SYFT_STUB = """\
#!/bin/sh
# Stub catalogue tool: records every invocation and writes the canned
# outputs named by -o arguments.
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
prev=
for arg in "$@"; do
  case $prev in
    -o)
      out=${arg#*=}
      printf '{"descriptor": {"name": "syft"}, "artifactRelationships": []}\\n' >"$out"
      ;;
  esac
  prev=$arg
done
exit "${SYFT_STUB_RC:-0}"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "gates").mkdir(parents=True)
    (root / "bin").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "gates" / module, root / "ci" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "run-sbom.sh", root / "ci" / "run-sbom.sh")
    syft = root / "bin" / "syft"
    syft.write_text(_SYFT_STUB, encoding="utf-8")
    syft.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci"),
        "STUB_LOG": str(sandbox / "syft.log"),
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    contract = supply_chain.prepare_sbom(
        sandbox, env, sandbox / "reports" / "supply-chain-sbom.env"
    )
    env.update(contract)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "run-sbom.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "syft.log").read_text(encoding="utf-8").splitlines()


def test_prepare_emits_the_digest_target_and_the_catalogue_argv(
    sandbox: Path, tmp_path: Path
) -> None:
    values = supply_chain.prepare_sbom(
        sandbox, _gate_env(sandbox), tmp_path / "sbom.env"
    )
    assert values == {
        "SC_TARGET": f"{IMAGE_PATH}@{DIGEST}",
        "SC_REGISTRY": REGISTRY,
        "SC_SBOM_ARGS": (
            f"{IMAGE_PATH}@{DIGEST}"
            " -o spdx-json=reports/sbom.spdx.json"
            " -o cyclonedx-json=reports/sbom.cdx.json"
            " -o syft-json=reports/sbom.syft.json"
        ),
    }
    assert SECRET not in (tmp_path / "sbom.env").read_text(encoding="utf-8")


def test_prepare_rejects_a_bare_tag_target(sandbox: Path, tmp_path: Path) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sbom(
            sandbox, _gate_env(sandbox, IMAGE_DIGEST="staging"), tmp_path / "sbom.env"
        )
    assert "staging" in str(raised.value)
    assert not (tmp_path / "sbom.env").exists()


@pytest.mark.parametrize(
    "variable",
    ["IMAGE_DIGEST", "CI_REGISTRY", "CI_REGISTRY_IMAGE", "CI_REGISTRY_USER", "CI_REGISTRY_PASSWORD"],
)
def test_prepare_fails_closed_on_a_missing_input_naming_it(
    sandbox: Path, variable: str
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sbom(
            sandbox, _gate_env(sandbox, **{variable: ""}), sandbox / "no.env"
        )
    assert variable in str(raised.value)


def test_wrapper_catalogues_the_staged_digest(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert f"{IMAGE_PATH}@{DIGEST}" in argv
    assert ":staging" not in argv
    for output in (
        "spdx-json=reports/sbom.spdx.json",
        "cyclonedx-json=reports/sbom.cdx.json",
        "syft-json=reports/sbom.syft.json",
    ):
        assert output in argv


def test_wrapper_hands_the_credentials_to_the_tool_through_the_environment_only(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert SECRET not in " ".join(_argv_log(sandbox))
    assert SECRET not in result.stdout + result.stderr


def test_wrapper_propagates_the_tool_verdict(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, SYFT_STUB_RC="1")
    assert result.returncode != 0


def test_wrapper_needs_the_tool_on_path(sandbox: Path) -> None:
    env = _gate_env(sandbox)
    contract = supply_chain.prepare_sbom(
        sandbox, env, sandbox / "reports" / "supply-chain-sbom.env"
    )
    env.update(contract)
    env["PATH"] = "/usr/bin:/bin"
    result = subprocess.run(
        [str(sandbox / "ci" / "run-sbom.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "syft" in result.stderr
