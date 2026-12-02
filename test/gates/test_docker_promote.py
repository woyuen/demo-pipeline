"""The image promotion gate: preparation (evidence audit), wrapper.

Ported from spec/docker_promote_spec.sh, hermetically: buildah is a stub on
PATH; no network, no registry. The preparation audits the complete evidence
set and the digest equality before anything is promoted.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import contracts, docker_promote

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = (
    "__init__.py",
    "contracts.py",
    "docker_promote.py",
    "local.py",
)

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
OTHER_DIGEST = "sha256:" + "b" * 64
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
  login)
    stdin_bytes=$(wc -c | tr -d '[:space:]')
    printf 'login stdin bytes: %s\\n' "$stdin_bytes" >>"$STUB_LOG"
    exit "${STUB_LOGIN_RC:-0}"
    ;;
  pull) exit "${STUB_PULL_RC:-0}" ;;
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
    shutil.copy2(
        REPO_ROOT / "ci" / "run-docker-promote.sh", root / "ci" / "run-docker-promote.sh"
    )
    buildah = root / "bin" / "buildah"
    buildah.write_text(_BUILDAH_STUB, encoding="utf-8")
    buildah.chmod(0o755)
    # The complete evidence set the promotion audits, as the pipeline's
    # evidence jobs publish it (reports/ is where every gate writes).
    for report in docker_promote.EVIDENCE_REPORTS:
        path = root / report
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{"evidence"}\n', encoding="utf-8")
    (root / "reports" / "image-digest.txt").write_text(f"{DIGEST}\n", encoding="utf-8")
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci"),
        "STUB_LOG": str(sandbox / "buildah.log"),
        "STUB_DIGEST_DEFAULT": DIGEST,
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
        "CI_COMMIT_SHA": COMMIT,
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    # The real preparation writes the contract the wrapper consumes.
    contract = docker_promote.prepare(
        sandbox, env, sandbox / "reports" / "docker-promote.env"
    )
    env.update(contract)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "run-docker-promote.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "buildah.log").read_text(encoding="utf-8").splitlines()


def test_prepare_audits_the_complete_evidence_set(
    sandbox: Path, tmp_path: Path
) -> None:
    values = docker_promote.prepare(
        sandbox, _gate_env(sandbox), tmp_path / "promote.env"
    )
    assert values["PROMOTE_STAGED_REF"] == f"{IMAGE_PATH}@{DIGEST}"
    # The staged digest is carried as its own contract value: the wrapper
    # compares the retained digest against it without extracting anything.
    assert values["PROMOTE_STAGED_DIGEST"] == DIGEST
    assert values["PROMOTE_PUBLISHED_TAG"] == COMMIT
    assert values["PROMOTE_IMAGE_PATH"] == IMAGE_PATH
    assert "SECRET" not in (tmp_path / "promote.env").read_text(encoding="utf-8")


def test_prepare_fails_naming_a_missing_evidence_report(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "reports" / "grype-sca.sarif").unlink()
    with pytest.raises(contracts.ContractError) as raised:
        docker_promote.prepare(sandbox, _gate_env(sandbox), tmp_path / "promote.env")
    assert "grype-sca.sarif" in str(raised.value)
    assert not (tmp_path / "promote.env").exists()


def test_prepare_requires_no_container_scan_report(
    sandbox: Path, tmp_path: Path
) -> None:
    """The container scan is gone: its report is no evidence at all, and the
    SCA report the audit expects is the grype one."""
    assert not (sandbox / "reports" / "trivy-image.sarif").exists()
    assert not (sandbox / "reports" / "trivy-sca.sarif").exists()
    assert "reports/grype-sca.sarif" in docker_promote.EVIDENCE_REPORTS
    assert "reports/trivy-iac.sarif" in docker_promote.EVIDENCE_REPORTS
    docker_promote.prepare(sandbox, _gate_env(sandbox), tmp_path / "promote.env")


def test_prepare_fails_naming_an_empty_evidence_report(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "reports" / "vex.openvex.json").write_text("", encoding="utf-8")
    with pytest.raises(contracts.ContractError) as raised:
        docker_promote.prepare(sandbox, _gate_env(sandbox), tmp_path / "promote.env")
    assert "vex.openvex.json" in str(raised.value)


def test_prepare_fails_when_the_recorded_and_scanned_digests_differ(
    sandbox: Path, tmp_path: Path
) -> None:
    (sandbox / "reports" / "image-digest.txt").write_text(
        f"{OTHER_DIGEST}\n", encoding="utf-8"
    )
    with pytest.raises(contracts.ContractError) as raised:
        docker_promote.prepare(sandbox, _gate_env(sandbox), tmp_path / "promote.env")
    assert DIGEST in str(raised.value)
    assert OTHER_DIGEST in str(raised.value)


def test_prepare_fails_closed_when_no_digest_was_recorded(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        docker_promote.prepare(
            sandbox, _gate_env(sandbox, IMAGE_DIGEST=""), tmp_path / "promote.env"
        )
    assert "IMAGE_DIGEST" in str(raised.value)


def test_prepare_fails_closed_on_a_malformed_scanned_digest(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        docker_promote.prepare(
            sandbox, _gate_env(sandbox, IMAGE_DIGEST="staging"), tmp_path / "promote.env"
        )
    assert "IMAGE_DIGEST" in str(raised.value)


def test_prepare_fails_closed_on_a_missing_registry_variable(
    sandbox: Path, tmp_path: Path
) -> None:
    with pytest.raises(contracts.ContractError) as raised:
        docker_promote.prepare(
            sandbox, _gate_env(sandbox, CI_COMMIT_SHA=""), tmp_path / "promote.env"
        )
    assert "CI_COMMIT_SHA" in str(raised.value)


def test_wrapper_fetches_by_digest_and_publishes_the_commit_tag(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert f"docker://{IMAGE_PATH}@{DIGEST}" in argv
    assert f"docker://{IMAGE_PATH}:{COMMIT}" in argv
    assert ":staging" not in argv
    assert "latest" not in argv


def test_wrapper_writes_both_pushed_digest_artifacts_on_success(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "pushed-image-digest.txt").read_text(
        encoding="utf-8"
    ) == f"{DIGEST}\n"
    assert (sandbox / "reports" / "pushed-image.env").read_text(
        encoding="utf-8"
    ) == f"PUSHED_IMAGE_DIGEST={DIGEST}\n"


def test_wrapper_fails_closed_naming_the_authentication_failure(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_LOGIN_RC="1")
    assert result.returncode != 0
    assert "authentication" in result.stderr
    assert "pull" not in " ".join(_argv_log(sandbox))


def test_wrapper_fails_closed_when_the_digest_fetch_fails(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_PULL_RC="1")
    assert result.returncode != 0
    assert "fetch" in result.stderr
    assert "push" not in " ".join(_argv_log(sandbox))
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_on_a_push_error(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_PUSH_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_when_the_push_reports_no_digest(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_NO_DIGEST="1")
    assert result.returncode != 0
    assert "digest" in result.stderr
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_naming_both_digests_on_a_mismatch(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_DIGEST_DEFAULT=OTHER_DIGEST)
    assert result.returncode != 0
    stderr = result.stderr
    assert OTHER_DIGEST in stderr
    assert DIGEST in stderr
    # Evidence either way: the registry retained this digest for the tag.
    assert (sandbox / "reports" / "pushed-image-digest.txt").read_text(
        encoding="utf-8"
    ) == f"{OTHER_DIGEST}\n"


def test_wrapper_keeps_the_credential_out_of_arguments_and_output(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    login_lines = [line for line in _argv_log(sandbox) if "login" in line]
    assert any("login stdin bytes:" in line for line in login_lines)
    assert SECRET not in result.stdout + result.stderr
    for path in sandbox.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8", errors="ignore")
