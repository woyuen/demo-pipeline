"""The supply-chain sbom gate: the merged catalogue wrapper (design D5).

The trivial prepare → execution pair is merged: the wrapper guards the
trivial inputs it consumes fail-closed (naming what is missing, the
recorded digest validated as a sha256 identity) and composes the catalogue
argv itself — no preparation job, no contract dotenv. Hermetically: syft is
a stub on PATH; no registry, no network. The SBOM documents themselves are
validated by the consuming VEX preparation.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
OTHER_DIGEST = "sha256:" + "b" * 64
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
    (root / "ci").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "lib.sh", root / "ci" / "lib.sh")
    shutil.copy2(REPO_ROOT / "ci" / "run-sbom.sh", root / "ci" / "run-sbom.sh")
    syft = root / "bin" / "syft"
    syft.write_text(_SYFT_STUB, encoding="utf-8")
    syft.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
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


def test_wrapper_catalogues_the_staged_digest(sandbox: Path) -> None:
    # The wrapper composes the catalogue argv itself: the staged digest —
    # the only address, as a bare registry reference (syft's scheme — the
    # docker:// scheme is cosign's and makes syft look for a local Docker
    # daemon) — and the three documented outputs.
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert f"{IMAGE_PATH}@{DIGEST}" in argv
    assert "docker://" not in argv
    assert ":staging" not in argv
    for output in (
        "spdx-json=reports/sbom.spdx.json",
        "cyclonedx-json=reports/sbom.cdx.json",
        "syft-json=reports/sbom.syft.json",
    ):
        assert output in argv


@pytest.mark.parametrize(
    "variable",
    [
        "IMAGE_DIGEST",
        "CI_REGISTRY",
        "CI_REGISTRY_IMAGE",
        "CI_REGISTRY_USER",
        "CI_REGISTRY_PASSWORD",
    ],
)
def test_wrapper_fails_closed_on_a_missing_input_naming_it(
    sandbox: Path, variable: str
) -> None:
    result = _run_wrapper(sandbox, **{variable: ""})
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "syft.log").exists()


def test_wrapper_rejects_a_digest_that_is_not_a_sha256_identity(
    sandbox: Path,
) -> None:
    # The recorded digest arrives through the dotenv report; a malformed one
    # (the bad sample of a build that recorded verbatim) fails the catalogue
    # closed before the registry is contacted.
    for bad in ("staging", "not-a-digest", f"sha256:{'a' * 63}", f"sha256:{'A' * 64}"):
        result = _run_wrapper(sandbox, IMAGE_DIGEST=bad)
        assert result.returncode != 0, bad
        assert "IMAGE_DIGEST" in result.stderr
        assert bad in result.stderr
        assert not (sandbox / "syft.log").exists()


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
    env = _gate_env(sandbox, PATH="/usr/bin:/bin")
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
