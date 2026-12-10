"""The image build gate: the merged execution wrapper (design D5).

The trivial prepare → execution pair is merged: the wrapper guards its own
inputs fail-closed (naming what is missing) and composes the staging
reference and the storage-conf path itself — no preparation job, no
contract dotenv. Hermetic: buildah is a stub on PATH (controllable exit
codes, canned digest); no network, no container.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
COMMIT = "c" * 40
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

_BUILDAH_STUB = """\
#!/bin/sh
# Stub buildah: records every invocation (and, for login, the byte count read
# from standard input — never the bytes) plus the CONTAINERS_STORAGE_CONF in
# effect, writes the pushed digest to --digestfile and returns controllable
# results.
: "${STUB_LOG:?STUB_LOG must be set}"
: "${STUB_DIGEST_DEFAULT:?STUB_DIGEST_DEFAULT must be set}"
printf '%s STORAGE_CONF=%s\\n' "$*" "${CONTAINERS_STORAGE_CONF:-}" >>"$STUB_LOG"
case ${1:-} in
  build)
    if [ -n "${STUB_BUILD_CONF_RC:-}" ] && [ -n "${CONTAINERS_STORAGE_CONF:-}" ]; then
      # Simulates an unusable cached storage: the build fails whenever it
      # runs against the persisted storage conf (the bad sample: a truncated
      # storage archive in the restored cache).
      exit "$STUB_BUILD_CONF_RC"
    fi
    exit "${STUB_BUILD_RC:-0}"
    ;;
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
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-docker-build.sh", root / "ci" / "common" / "wrappers" / "run-docker-build.sh")
    shutil.copy2(REPO_ROOT / "Dockerfile", root / "Dockerfile")
    buildah = root / "bin" / "buildah"
    buildah.write_text(_BUILDAH_STUB, encoding="utf-8")
    buildah.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(sandbox / "buildah.log"),
        "STUB_DIGEST_DEFAULT": DIGEST,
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
        [str(sandbox / "ci" / "common" / "wrappers" / "run-docker-build.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "buildah.log").read_text(encoding="utf-8").splitlines()


@pytest.mark.parametrize(
    "variable",
    ("CI_REGISTRY", "CI_REGISTRY_IMAGE", "CI_REGISTRY_USER", "CI_REGISTRY_PASSWORD"),
)
def test_wrapper_fails_closed_on_a_missing_registry_variable(
    sandbox: Path, variable: str
) -> None:
    # The merged trivial pair: the wrapper guards the inputs it consumes,
    # naming what is missing, before any tool runs.
    result = _run_wrapper(sandbox, **{variable: ""})
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "buildah.log").exists()


def test_wrapper_fails_closed_when_the_dockerfile_is_missing(sandbox: Path) -> None:
    (sandbox / "Dockerfile").unlink()
    result = _run_wrapper(sandbox)
    assert result.returncode != 0
    assert "Dockerfile" in result.stderr
    assert not (sandbox / "buildah.log").exists()


def test_wrapper_fails_closed_when_the_build_tool_is_missing(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, PATH="/usr/bin:/bin")
    assert result.returncode != 0
    assert "buildah" in result.stderr
    assert not (sandbox / "buildah.log").exists()


def test_wrapper_fails_closed_on_a_build_error_and_writes_no_artifact(
    sandbox: Path,
) -> None:
    # A build failure fails both the cached and the cold attempt: the
    # fallback must not mask a real failure.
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
    # The wrapper composes the staging reference from the pipeline variables
    # and pushes exactly that: never a final reference, never a floating tag.
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    push_lines = [line for line in _argv_log(sandbox) if "docker://" in line]
    assert any(f"docker://{IMAGE_PATH}:staging" in line for line in push_lines)
    assert all(f":{COMMIT}" not in line for line in push_lines)
    assert all("latest" not in line for line in push_lines)


def test_wrapper_builds_cold_into_the_ephemeral_storage(sandbox: Path) -> None:
    # The build cache is removed (design D1, revised decision): the build is
    # cold and ephemeral — no storage conf, no --layers, no cache declaration
    # on the job. The measured facts stay in the header for a future change.
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    lines = _argv_log(sandbox)
    build_lines = [line for line in lines if line.startswith("build ")]
    assert build_lines, lines
    build = build_lines[0]
    assert " --layers " not in build
    # The stub logs the CONTAINERS_STORAGE_CONF in effect: the cold build
    # runs with none.
    assert build.endswith("STORAGE_CONF=")
    assert not (sandbox / ".buildah").exists()
    # The staging guarantees are intact.
    push_lines = [line for line in lines if "docker://" in line]
    assert any(f"docker://{IMAGE_PATH}:staging" in line for line in push_lines)
    assert (sandbox / "reports" / "image.env").read_text(encoding="utf-8") == (
        f"IMAGE_DIGEST={DIGEST}\n"
    )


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
    # the consuming steps (the catalogue wrapper and the promotion) fail the
    # pipeline one step later, naming IMAGE_DIGEST.
    result = _run_wrapper(sandbox, STUB_DIGEST_DEFAULT="not-a-digest")
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "image.env").read_text(encoding="utf-8") == (
        "IMAGE_DIGEST=not-a-digest\n"
    )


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
