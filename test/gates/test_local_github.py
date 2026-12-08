"""The GitHub local entry (design D5, D6 of the local-emulation change).

`ci/local-github.sh` composes the pinned `act` invocation and carries no
gate policy of its own. Its guards are tested hermetically: docker and act
are stubs on PATH, the pinned image file is a sandbox copy, no network, no
container, no pull.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

RUNNER_REF = "runner.test/act:9.9.9@sha256:" + "c" * 64
NODE_MUSL_REF = "runner.test/node-musl:9.9.9@sha256:" + "d" * 64
NODE_GLIBC_REF = "runner.test/node-glibc:9.9.9@sha256:" + "e" * 64
PLATFORM = "ubuntu-24.04"
TOOLCACHE = "act-toolcache"

_DOCKER_STUB = """\
#!/bin/sh
# Stub docker: records every invocation, returns controllable results.
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  version) exit "${STUB_VERSION_RC:-0}" ;;
  cp) exit "${STUB_CP_RC:-0}" ;;
  run) exit "${STUB_RUN_RC:-0}" ;;
esac
exit 0
"""

_ACT_STUB = """\
#!/bin/sh
# Stub act: records every invocation, returns controllable results.
: "${STUB_ACT_LOG:?STUB_ACT_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_ACT_LOG"
exit "${STUB_ACT_RC:-0}"
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "local-github.sh", root / "ci" / "local-github.sh")
    (root / "ci" / "tool-images.env").write_text(
        f"ACT_RUNNER_IMAGE={RUNNER_REF}\n"
        f"ACT_NODE_IMAGE={NODE_MUSL_REF}\n"
        f"NODE_IMAGE={NODE_GLIBC_REF}\n",
        encoding="utf-8",
    )
    for name, stub in (("docker", _DOCKER_STUB), ("act", _ACT_STUB)):
        stub_path = root / "bin" / name
        stub_path.write_text(stub, encoding="utf-8")
        stub_path.chmod(0o755)
    return root


def _entry_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(sandbox / "docker.log"),
        "STUB_ACT_LOG": str(sandbox / "act.log"),
    }
    env.update(extra)
    return env


def _run_entry(sandbox: Path, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _entry_env(sandbox)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "local-github.sh"), *args],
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


def _act_tokens(sandbox: Path) -> list[list[str]]:
    path = sandbox / "act.log"
    if not path.exists():
        return []
    return [line.split() for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize(
    "variable", ["ACT_RUNNER_IMAGE", "ACT_NODE_IMAGE", "NODE_IMAGE"]
)
def test_entry_fails_closed_on_a_missing_pinned_entry(
    sandbox: Path, variable: str
) -> None:
    # The deliberately bad sample: the pinned file lacks exactly this entry
    # (the other two stay), and the guard names it before anything runs: no
    # container, no emulator.
    other = {
        "ACT_RUNNER_IMAGE": RUNNER_REF,
        "ACT_NODE_IMAGE": NODE_MUSL_REF,
        "NODE_IMAGE": NODE_GLIBC_REF,
    }
    (sandbox / "ci" / "tool-images.env").write_text(
        "".join(
            f"{name}={ref}\n" for name, ref in other.items() if name != variable
        ),
        encoding="utf-8",
    )
    result = _run_entry(sandbox)
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "act.log").exists()


def test_entry_fails_closed_when_the_container_runtime_is_missing(
    sandbox: Path,
) -> None:
    # Only the sandbox bin is searched: no host tool (a real docker) can
    # satisfy the guard, so the missing runtime is the failure named.
    (sandbox / "bin" / "docker").unlink()
    result = _run_entry(sandbox, PATH=str(sandbox / "bin"))
    assert result.returncode != 0
    assert "docker" in result.stderr
    assert not (sandbox / "act.log").exists()


def test_entry_fails_closed_when_the_container_runtime_is_unreachable(
    sandbox: Path,
) -> None:
    result = _run_entry(sandbox, STUB_VERSION_RC="1")
    assert result.returncode != 0
    assert "docker" in result.stderr
    assert not (sandbox / "act.log").exists()


def test_entry_fails_closed_when_the_emulator_is_missing(sandbox: Path) -> None:
    # The emulator stub is not on PATH (only the sandbox bin is searched, so
    # no host tool can leak in): the entry fails closed, naming the emulator.
    (sandbox / "bin" / "act").unlink()
    result = _run_entry(sandbox, PATH=str(sandbox / "bin"))
    assert result.returncode != 0
    assert "act" in result.stderr


def test_entry_passes_the_pinned_runner_image_as_the_platform_mapping(
    sandbox: Path,
) -> None:
    # The runner image comes from the pinned file (the sandbox copy carries
    # a distinctive reference) as act's -P mapping for the workflows'
    # ubuntu-24.04 label. Measured: that mapping also suppresses act's
    # first-run default-image prompt, so no act configuration file is
    # needed.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argvs = _act_tokens(sandbox)
    assert len(argvs) == 1, argvs
    argv = argvs[0]
    assert argv[argv.index("-P") + 1] == f"{PLATFORM}={RUNNER_REF}"


def test_entry_leaves_the_daemon_socket_to_act_default(sandbox: Path) -> None:
    # Measured: act auto-detects the docker daemon socket and bind-mounts it
    # into every emulated job by default (the workflows' fallback jobs run
    # docker on the runner through it). The wrapper passes no socket flag of
    # its own — in particular it never disables the mount (act's `-` value).
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argv = _act_tokens(sandbox)[0]
    assert "--container-daemon-socket" not in argv


def test_entry_extracts_node_from_both_pinned_images(sandbox: Path) -> None:
    # Measured: act's JavaScript actions (upload-artifact, cache) exec node
    # inside the job container, and images without node fail them (act
    # issue #107); the CLI container options are ignored for jobs that
    # declare container:, so the binaries are extracted from the pinned
    # images instead: the glibc node from NODE_IMAGE, the musl node from
    # ACT_NODE_IMAGE.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    log = _docker_argv(sandbox)
    creates = [line for line in log if line.startswith("create --name act-node-extract")]
    assert NODE_GLIBC_REF in creates[0]
    assert NODE_MUSL_REF in creates[1]
    copies = [line for line in log if line.startswith("cp -L act-node-extract:/usr/local/bin/node")]
    assert len(copies) == 2
    # Each variant also carries node's linked shared libraries (the stub
    # succeeds on the first layout, so one copy per library per variant).
    for lib in ("libatomic.so.1", "libstdc++.so.6", "libgcc_s.so.1"):
        assert len([line for line in log if line.startswith(f"cp -L act-node-extract:/usr/lib/{lib}")]) == 2
    # Every extraction cleans its helper up, and the last cleanup happens
    # before the seeding run starts.
    cleanups = [i for i, line in enumerate(log) if line.startswith("rm -f act-node-extract")]
    assert len(cleanups) == 4
    first_run = next(i for i, line in enumerate(log) if line.startswith("run --rm"))
    assert cleanups[-1] < first_run


def test_entry_seeds_the_act_toolcache_volume_with_the_extracted_node(
    sandbox: Path,
) -> None:
    # The helper copies the extracted pair and the launcher into act's
    # persistent toolcache volume — running the pinned alpine node image,
    # mounted read-only from the host temporary directory, never executing
    # the extracted binaries.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    log = _docker_argv(sandbox)
    runs = [line for line in log if line.startswith("run --rm")]
    assert len(runs) == 1, log
    run = runs[0]
    assert NODE_MUSL_REF in run
    assert "--volume act-toolcache:/tc" in run
    assert "--volume" in run and "/src:ro" in run
    assert "cp -r /src/glibc /src/musl" in run
    assert "chmod -R 0755" in run


def test_entry_extends_the_emulated_path_to_the_seeded_node(sandbox: Path) -> None:
    # Measured: /opt/hostedtoolcache (the seeded volume) is not on the
    # emulated PATH, so the wrapper extends it, launcher first.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argv = _act_tokens(sandbox)[0]
    env = argv[argv.index("--env") + 1]
    assert env == (
        "PATH=/opt/hostedtoolcache:/usr/local/bin:/usr/local/sbin:"
        "/usr/sbin:/usr/bin:/sbin:/bin"
    )


def test_entry_supplies_the_pinned_actions_boolean_defaults(sandbox: Path) -> None:
    # Measured: the real Actions runner materializes an action's defaults
    # for unset inputs; act does not, so strict boolean inputs arrive empty
    # and the action rejects them. The wrapper supplies the defaults of the
    # pinned actions — act-only values, matching what the runner would
    # pass.
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argv = _act_tokens(sandbox)[0]
    supplied = {
        argv[i + 1].split("=", 1)[0]: argv[i + 1].split("=", 1)[1]
        for i, token in enumerate(argv)
        if token == "--env" and argv[i + 1].startswith("INPUT_")
    }
    assert supplied == {
        "INPUT_INCLUDE-HIDDEN-FILES": "false",
        "INPUT_OVERWRITE": "false",
        "INPUT_ARCHIVE": "true",
        "INPUT_MERGE-MULTIPLE": "false",
        "INPUT_SKIP-DECOMPRESS": "false",
        "INPUT_FAIL-ON-CACHE-MISS": "false",
        "INPUT_LOOKUP-ONLY": "false",
        "INPUT_SAVE-ALWAYS": "false",
    }


def test_entry_fails_closed_when_node_extraction_fails(sandbox: Path) -> None:
    # A failed extraction stops the entry before any emulator runs, naming
    # the step.
    result = _run_entry(sandbox, STUB_CP_RC="1")
    assert result.returncode != 0
    assert "extract" in result.stderr
    assert not (sandbox / "act.log").exists()


def test_job_names_run_one_invocation_each(sandbox: Path) -> None:
    # Measured: act's --job flag takes exactly one job name (repeating it
    # finds no stages), so each requested job name is one act invocation,
    # and the first failure stops the run.
    result = _run_entry(sandbox, "sast", "sca")
    assert result.returncode == 0, result.stderr
    argvs = _act_tokens(sandbox)
    assert [argv[argv.index("-j") + 1] for argv in argvs] == ["sast", "sca"]


def test_no_job_name_runs_every_job_in_one_invocation(sandbox: Path) -> None:
    result = _run_entry(sandbox)
    assert result.returncode == 0, result.stderr
    argvs = _act_tokens(sandbox)
    assert len(argvs) == 1, argvs
    assert "-j" not in argvs[0]


def test_a_failing_job_stops_the_selection_and_propagates_its_code(
    sandbox: Path,
) -> None:
    result = _run_entry(sandbox, "sast", "sca", STUB_ACT_RC="2")
    assert result.returncode == 2
    argvs = _act_tokens(sandbox)
    assert [argv[argv.index("-j") + 1] for argv in argvs] == ["sast"]


def test_the_wrapper_and_the_package_scripts_carry_no_digest_literal() -> None:
    # Single source (design D3): the pinned file is the only place a digest
    # may live; the wrappers and the package scripts reference it by name.
    for path in (REPO_ROOT / "ci" / "local-github.sh", REPO_ROOT / "package.json"):
        assert "@sha256:" not in path.read_text(encoding="utf-8"), path
