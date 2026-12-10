"""The GitLab local entry (design D5, D6 of the local-emulation change).

`ci/gitlab/local-gitlab.sh` composes the pinned `gitlab-ci-local` invocation and
carries no gate policy of its own. Its guards are tested hermetically:
docker and gitlab-ci-local are stubs on PATH, the pinned image file is a
sandbox copy, no network, no container, no pull.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

CONTAINER_NAME = "demo-pipeline-local-registry"
LOOPBACK = "127.0.0.1:5000"
REGISTRY_REF = "registry.test/lr:9.9.9@sha256:" + "b" * 64

_DOCKER_STUB = """\
#!/bin/sh
# Stub docker: records every invocation, returns controllable results.
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  version) exit "${STUB_VERSION_RC:-0}" ;;
  run) exit "${STUB_RUN_RC:-0}" ;;
esac
exit 0
"""

_GITLAB_CI_LOCAL_STUB = """\
#!/bin/sh
# Stub gitlab-ci-local: records every invocation, returns controllable results.
: "${STUB_GCL_LOG:?STUB_GCL_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_GCL_LOG"
exit "${STUB_GCL_RC:-0}"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "tools").mkdir(parents=True)
    (root / "ci" / "gitlab").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(
        REPO_ROOT / "ci" / "gitlab" / "local-gitlab.sh",
        root / "ci" / "gitlab" / "local-gitlab.sh",
    )
    (root / "ci" / "common" / "tools" / "tool-images.env").write_text(
        f"LOCAL_REGISTRY_IMAGE={REGISTRY_REF}\n", encoding="utf-8"
    )
    for name, stub in (("docker", _DOCKER_STUB), ("gitlab-ci-local", _GITLAB_CI_LOCAL_STUB)):
        stub_path = root / "bin" / name
        stub_path.write_text(stub, encoding="utf-8")
        stub_path.chmod(0o755)
    return root


def _entry_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(sandbox / "docker.log"),
        "STUB_GCL_LOG": str(sandbox / "gitlab-ci-local.log"),
    }
    env.update(extra)
    return env


def _run_entry(sandbox: Path, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _entry_env(sandbox)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "gitlab" / "local-gitlab.sh"), *args],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _docker_argv(sandbox: Path) -> list[str]:
    path = sandbox / "docker.log"
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8").splitlines()


def _gcl_tokens(sandbox: Path) -> list[list[str]]:
    """The stubbed emulator's invocations, tokenized."""
    path = sandbox / "gitlab-ci-local.log"
    if not path.exists():
        return []
    return [line.split() for line in path.read_text(encoding="utf-8").splitlines()]


_FLAGS_WITH_A_VALUE = ("--variable", "--network", "--volume", "--state-dir")


def _positional(argv: list[str]) -> list[str]:
    """The emulator's positional arguments (the job names), skipping the
    composition flags and their values."""
    positional: list[str] = []
    skip_next = False
    for token in argv:
        if skip_next:
            skip_next = False
            continue
        if token in _FLAGS_WITH_A_VALUE:
            skip_next = True
            continue
        if not token.startswith("--") and "=" not in token:
            positional.append(token)
    return positional


@pytest.mark.parametrize("variable", ["LOCAL_REGISTRY_IMAGE"])
def test_entry_fails_closed_on_a_missing_pinned_entry(
    sandbox: Path, variable: str
) -> None:
    # The deliberately bad sample: the pinned file lacks the entry. Nothing
    # runs: no container, no emulator.
    (sandbox / "ci" / "common" / "tools" / "tool-images.env").write_text(
        "SEMGREP_IMAGE=semgrep/semgrep:1.187.0@sha256:" + "a" * 64 + "\n",
        encoding="utf-8",
    )
    result = _run_entry(sandbox)
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "gitlab-ci-local.log").exists()
    assert not any("run " in line for line in _docker_argv(sandbox))


def test_entry_fails_closed_when_the_container_runtime_is_missing(
    sandbox: Path,
) -> None:
    # Only the sandbox bin is searched: no host tool (a real docker) can
    # satisfy the guard, so the missing runtime is the failure named.
    (sandbox / "bin" / "docker").unlink()
    result = _run_entry(sandbox, PATH=str(sandbox / "bin"))
    assert result.returncode != 0
    assert "docker" in result.stderr
    assert not (sandbox / "gitlab-ci-local.log").exists()


def test_entry_fails_closed_when_the_container_runtime_is_unreachable(
    sandbox: Path,
) -> None:
    result = _run_entry(sandbox, STUB_VERSION_RC="1")
    assert result.returncode != 0
    assert "docker" in result.stderr
    assert not (sandbox / "gitlab-ci-local.log").exists()


def test_entry_fails_closed_when_the_emulator_is_missing(sandbox: Path) -> None:
    # The emulator stub is not on PATH (only the sandbox bin is searched, so
    # no host tool can leak in): the entry stops before any container starts,
    # naming the emulator.
    (sandbox / "bin" / "gitlab-ci-local").unlink()
    result = _run_entry(sandbox, PATH=str(sandbox / "bin"))
    assert result.returncode != 0
    assert "gitlab-ci-local" in result.stderr
    assert not any("run " in line for line in _docker_argv(sandbox))


def test_entry_fails_closed_naming_the_port_when_the_registry_start_fails(
    sandbox: Path,
) -> None:
    # A failing `docker run` (a real port collision on 5000 is the expected
    # cause) fails the entry closed, naming the port, and starts no emulator.
    result = _run_entry(sandbox, STUB_RUN_RC="125")
    assert result.returncode != 0
    assert "5000" in result.stderr
    assert not (sandbox / "gitlab-ci-local.log").exists()


def test_job_names_pass_through_to_the_emulator(sandbox: Path) -> None:
    result = _run_entry(sandbox, "sast", "sca")
    assert result.returncode == 0, result.stderr
    argvs = _gcl_tokens(sandbox)
    assert len(argvs) == 1, argvs
    assert _positional(argvs[0]) == ["sast", "sca"]


def test_no_job_name_runs_every_job(sandbox: Path) -> None:
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argvs = _gcl_tokens(sandbox)
    assert len(argvs) == 1, argvs
    assert _positional(argvs[0]) == []


def test_entry_starts_the_pinned_registry_on_the_loopback_address(
    sandbox: Path,
) -> None:
    # The registry image comes from the pinned file (the sandbox copy carries
    # a distinctive reference), on the loopback address only, under a fixed
    # container name.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    run_lines = [line for line in _docker_argv(sandbox) if " run " in f" {line} "]
    assert run_lines, _docker_argv(sandbox)
    run = run_lines[0]
    assert REGISTRY_REF in run
    assert "-p 127.0.0.1:5000:5000" in run
    assert CONTAINER_NAME in run


def test_entry_stops_the_registry_when_the_run_ends(sandbox: Path) -> None:
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    log = _docker_argv(sandbox)
    assert log[-1].startswith("rm -f"), log
    assert CONTAINER_NAME in log[-1]


def test_entry_stops_the_registry_when_the_emulator_fails(sandbox: Path) -> None:
    # A failing emulated run still tears the container down and propagates
    # the emulator's exit code.
    result = _run_entry(sandbox, STUB_GCL_RC="3")
    assert result.returncode == 3
    log = _docker_argv(sandbox)
    assert log[-1].startswith("rm -f"), log
    assert CONTAINER_NAME in log[-1]


def test_entry_passes_the_local_registry_variables_with_dummy_credentials(
    sandbox: Path,
) -> None:
    # The emulated job environment gets the loopback registry, the project
    # image path derived from the repository name, and dummy credentials
    # composed at run time — the password appears in no committed file.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argvs = _gcl_tokens(sandbox)
    assert len(argvs) == 1, argvs
    variables = {
        token.split("=", 1)[0]: token.split("=", 1)[1]
        for token in argvs[0]
        if token.startswith("--") is False and "=" in token
    }
    assert variables["CI_REGISTRY"] == LOOPBACK
    assert variables["CI_REGISTRY_IMAGE"] == f"{LOOPBACK}/{sandbox.name}"
    assert variables["CI_REGISTRY_USER"]
    password = variables["CI_REGISTRY_PASSWORD"]
    assert password
    wrapper = (sandbox / "ci" / "gitlab" / "local-gitlab.sh").read_text(encoding="utf-8")
    assert password not in wrapper
    # The variables ride the emulator's --variable flag, not the host env.
    assert "--variable" in argvs[0]


def test_entry_passes_the_measured_local_accommodations(sandbox: Path) -> None:
    # Measured on the first real run (2026-12-08): the emulator's job
    # container needs privileged mode (buildah's unshare) and the host
    # network (the loopback registry), and the plain-HTTP loopback registry
    # needs a generated insecure-registries conf mounted read-only at the
    # containers stack's system path.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argv = _gcl_tokens(sandbox)[0]
    assert "--privileged" in argv
    assert argv[argv.index("--network") + 1] == "host"
    volume = argv[argv.index("--volume") + 1]
    assert volume.endswith(":/etc/containers/registries.conf:ro")


def test_the_wrapper_and_the_package_scripts_carry_no_digest_literal() -> None:
    # Single source (design D3): the pinned file is the only place a digest
    # may live; the wrappers and the package scripts reference it by name.
    for path in (REPO_ROOT / "ci" / "gitlab" / "local-gitlab.sh", REPO_ROOT / "package.json"):
        assert "@sha256:" not in path.read_text(encoding="utf-8"), path


def test_the_pinned_entries_the_entry_reads_exist() -> None:
    text = (REPO_ROOT / "ci" / "common" / "tools" / "tool-images.env").read_text(encoding="utf-8")
    assert re.search(r"^LOCAL_REGISTRY_IMAGE=\S+@sha256:[0-9a-f]{64}$", text, re.MULTILINE)


def test_no_hook_invokes_an_emulator() -> None:
    # The hooks stay fast (design D6): the emulation is a manual developer
    # command, never a hook step.
    text = (REPO_ROOT / "lefthook.yml").read_text(encoding="utf-8")
    for token in ("ci:local", "ci:local:gh", "gitlab-ci-local", "local-gitlab", "local-github"):
        assert token not in text, token
    assert not re.search(r"\bact\b", text)
