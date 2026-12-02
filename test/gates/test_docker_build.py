"""The image build gate: preparation, execution wrapper, record step.

Ported from spec/docker_build_spec.sh, hermetically: buildah is a stub on
PATH (controllable exit codes, canned digest); no network, no container.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import contracts, docker_build, supply_chain

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = ("__init__.py", "contracts.py", "docker_build.py", "supply_chain.py", "local.py")

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
COMMIT = "c" * 40
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

_BUILDAH_STUB = """\
#!/bin/sh
# Stub buildah: records every invocation (and, for login, the byte count read
# from standard input — never the bytes), writes the pushed digest to
# --digestfile and returns controllable results.
: "${STUB_LOG:?STUB_LOG must be set}"
: "${STUB_DIGEST_DEFAULT:?STUB_DIGEST_DEFAULT must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  build) exit "${STUB_BUILD_RC:-0}" ;;
  login)
    stdin_bytes=$(wc -c | tr -d '[:space:]')
    printf 'login stdin bytes: %s\\n' "$stdin_bytes" >>"$STUB_LOG"
    exit "${STUB_LOGIN_RC:-0}"
    ;;
  push)
    prev=
    for arg in "$@"; do
      if [ "$prev" = --digestfile ] && [ -n "$arg" ]; then
        if [ -n "${STUB_NO_DIGEST:-}" ]; then
          : >"$arg"
        else
          printf '%s\\n' "$STUB_DIGEST_DEFAULT" >"$arg"
        fi
      fi
      prev=$arg
    done
    exit "${STUB_PUSH_RC:-0}"
    ;;
esac
exit 0
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "gates").mkdir(parents=True)
    (root / "bin").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "gates" / module, root / "ci" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "run-docker-build.sh", root / "ci" / "run-docker-build.sh")
    shutil.copy2(REPO_ROOT / "Dockerfile", root / "Dockerfile")
    buildah = root / "bin" / "buildah"
    buildah.write_text(_BUILDAH_STUB, encoding="utf-8")
    buildah.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci"),
        "STUB_LOG": str(sandbox / "buildah.log"),
        "STUB_DIGEST_DEFAULT": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
    }
    env.update(extra)
    return env


def _run_wrapper(
    sandbox: Path, prepare_contract: bool = True, **env_extra: str
) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    if prepare_contract:
        # The real preparation writes the contract the wrapper consumes.
        contract = docker_build.prepare(
            sandbox, env, sandbox / "reports" / "docker-build.env"
        )
        env.update(contract)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "run-docker-build.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "buildah.log").read_text(encoding="utf-8").splitlines()


def test_prepare_writes_the_contract_from_the_real_repository(tmp_path: Path) -> None:
    values = docker_build.prepare(REPO_ROOT, _gate_env(tmp_path), tmp_path / "build.env")
    # The staging reference is composed and carried; the image-path key
    # folds into it (its only consumer was the wrapper's composition).
    assert values == {
        "BUILD_REGISTRY": REGISTRY,
        "BUILD_STAGING_REF": f"{IMAGE_PATH}:staging",
    }


def test_prepare_fails_closed_on_a_missing_registry_variable(
    sandbox: Path, tmp_path: Path
) -> None:
    for variable in (
        "CI_REGISTRY",
        "CI_REGISTRY_IMAGE",
        "CI_REGISTRY_USER",
        "CI_REGISTRY_PASSWORD",
    ):
        with pytest.raises(contracts.ContractError) as raised:
            docker_build.prepare(
                sandbox, _gate_env(sandbox, **{variable: ""}), tmp_path / "build.env"
            )
        assert variable in str(raised.value)
        assert not (tmp_path / "build.env").exists()


def test_prepare_fails_closed_when_the_dockerfile_is_missing(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "Dockerfile").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        docker_build.prepare(sandbox, _gate_env(sandbox), tmp_path / "build.env")
    assert "Dockerfile" in str(raised.value)


def test_wrapper_fails_closed_when_the_build_tool_is_missing(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, PATH="/usr/bin:/bin")
    assert result.returncode != 0
    assert "buildah" in result.stderr
    assert not (sandbox / "buildah.log").exists()


def test_wrapper_fails_closed_without_the_contract_before_any_build(
    sandbox: Path,
) -> None:
    # No preparation values in the environment: the shell fails closed on
    # the unset contract before the tool runs (never a defaulted build).
    result = _run_wrapper(sandbox, prepare_contract=False)
    assert result.returncode != 0
    assert not (sandbox / "buildah.log").exists()


def test_wrapper_fails_closed_on_a_build_error_and_writes_no_artifact(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_BUILD_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "reports" / "image-digest.txt").exists()
    assert not (sandbox / "reports" / "image.env").exists()


def test_wrapper_fails_closed_naming_the_authentication_failure(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_LOGIN_RC="1")
    assert result.returncode != 0
    assert "authentication" in result.stderr
    assert "push" not in " ".join(_argv_log(sandbox))
    assert not (sandbox / "reports" / "image-digest.txt").exists()


def test_wrapper_fails_closed_on_a_push_error(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_PUSH_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "reports" / "image.env").exists()


def test_wrapper_builds_and_pushes_the_staging_reference(sandbox: Path) -> None:
    # The preparation is bypassed: the contract values are hand-set, so the
    # wrapper's consumption of the composed reference is what's under test.
    result = _run_wrapper(
        sandbox,
        prepare_contract=False,
        BUILD_REGISTRY=REGISTRY,
        BUILD_STAGING_REF=f"{IMAGE_PATH}:staging",
    )
    assert result.returncode == 0, result.stderr
    push_lines = [line for line in _argv_log(sandbox) if "docker://" in line]
    assert any(f"docker://{IMAGE_PATH}:staging" in line for line in push_lines)
    assert all(f":{COMMIT}" not in line for line in push_lines)
    assert all("latest" not in line for line in push_lines)


def test_wrapper_records_the_push_result_verbatim_in_both_artifacts(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "image-digest.txt").read_text(encoding="utf-8") == (
        f"{DIGEST}\n"
    )
    assert (sandbox / "reports" / "image.env").read_text(encoding="utf-8") == (
        f"IMAGE_DIGEST={DIGEST}\n"
    )


def test_record_step_records_what_the_push_reported_without_a_format_grep(
    sandbox: Path,
) -> None:
    # A push result that is not a sha256 identity is recorded as reported:
    # the consuming preparations (supply chain, promotion) fail the
    # pipeline one step later, naming IMAGE_DIGEST.
    result = _run_wrapper(sandbox, STUB_DIGEST_DEFAULT="not-a-digest")
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "image.env").read_text(encoding="utf-8") == (
        "IMAGE_DIGEST=not-a-digest\n"
    )
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sbom(
            sandbox,
            {**_gate_env(sandbox), "IMAGE_DIGEST": "not-a-digest"},
            sandbox / "reports" / "supply-chain-sbom.env",
        )
    assert "IMAGE_DIGEST" in str(raised.value)


def test_record_step_writes_no_artifact_when_the_push_writes_no_digest(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_NO_DIGEST="1")
    assert result.returncode == 0, result.stderr
    assert not (sandbox / "reports" / "image-digest.txt").exists() or (
        sandbox / "reports" / "image-digest.txt"
    ).read_text(encoding="utf-8") == "\n"


def test_wrapper_authenticates_with_the_password_on_standard_input(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    login_lines = [line for line in _argv_log(sandbox) if "login" in line]
    assert any("login stdin bytes:" in line for line in login_lines)
    assert all(SECRET not in line for line in _argv_log(sandbox))


def test_wrapper_keeps_the_credential_out_of_output_and_artifacts(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert SECRET not in result.stdout + result.stderr
    for path in sandbox.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8", errors="ignore")
