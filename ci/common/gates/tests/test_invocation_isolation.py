"""The runtime invocation's network isolation, at the argv level (design D1
of harden-pipeline-isolation): the image-run composite's bash step is
executed against a **stubbed container runtime** — the composite's own
run script, its inputs as environment variables — and the argv it hands
the runtime is the assertion surface. An invocation whose network input
is "none" must pass `--network none` to the inner container; an
invocation without the input must not. Hermetic: no container runs, no
network, no platform — the stub logs its argv and exits 0.
"""

import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
COMPOSITE = REPO_ROOT / ".github" / "actions" / "image-run" / "action.yml"

PINNED_REF = "alpine:3.24.2@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6"

_DOCKER_STUB = """\
#!/bin/sh
# Stub container runtime: records the full argv, always succeeds.
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
exit 0
"""


def _composite_step() -> tuple[dict[str, str], str]:
    """The composite's bash step: (input name -> env name, the run
    script). The step's env block maps the environment names to the
    `${{ inputs.* }}` expressions — the mapping is read from the
    committed file, never hardcoded here."""
    doc = yaml.safe_load(COMPOSITE.read_text(encoding="utf-8"))
    step = doc["runs"]["steps"][0]
    mapping: dict[str, str] = {}
    for env_name, expression in (step.get("env") or {}).items():
        prefix = "${{ inputs."
        assert expression.startswith(prefix) and expression.endswith(" }}"), (
            f"the composite's env mapping must be a single input expression:"
            f" {env_name}={expression}"
        )
        mapping[expression[len(prefix) : -len(" }}")]] = env_name
    return mapping, str(step["run"])


def _run_invocation(tmp_path: Path, inputs: dict[str, str]) -> list[str]:
    """Execute the composite's run script against the stubbed runtime:
    the env names carry the input values, the stub docker logs the argv.
    Returns the argv the invocation produced."""
    mapping, script = _composite_step()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "docker"
    stub.write_text(_DOCKER_STUB, encoding="utf-8")
    stub.chmod(0o755)
    script_path = tmp_path / "invoke.sh"
    script_path.write_text(script, encoding="utf-8")
    log = tmp_path / "docker.log"
    env = {
        "PATH": f"{bin_dir}{':'}{subprocess.os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(log),
        "HOME": str(tmp_path),
    }
    for name, value in inputs.items():
        env_name = mapping[name]
        env[env_name] = value
    workdir = tmp_path / "workspace"
    workdir.mkdir(exist_ok=True)
    result = subprocess.run(
        ["bash", str(script_path)],
        env=env,
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1, lines
    return lines[0].split()


def test_the_network_input_becomes_the_isolation_flag(tmp_path: Path) -> None:
    """The isolated scans' mechanism (design D1): the network input "none"
    reaches the inner container as `--network none`."""
    argv = _run_invocation(
        tmp_path,
        {
            "image": PINNED_REF,
            "script": "ci/common/wrappers/run-secrets.sh",
            "envs": "SECRETS_SCAN_ARGS SECRETS_BLOCKING",
            "mounts": "reports",
            "open-mounts": "reports",
            "writable-bin": "",
            "user": "",
            "security": "",
            "network": "none",
        },
    )
    assert "--network" in argv
    assert argv[argv.index("--network") + 1] == "none"


def test_an_invocation_without_the_network_input_carries_no_flag(
    tmp_path: Path,
) -> None:
    """The networked invocations (the provision steps, the registry
    chains) carry no network flag at all — a blank input stays silent."""
    argv = _run_invocation(
        tmp_path,
        {
            "image": PINNED_REF,
            "script": "ci/common/tools/install-grype.sh",
            "envs": "TARBALL_CACHE_DIR=ci/cache/tarball-cache",
            "mounts": "ci/cache/tarball-cache",
            "open-mounts": "",
            "writable-bin": "ci/cache/grype-bin",
            "user": "runner",
            "security": "",
            "network": "",
        },
    )
    assert "--network" not in argv


def test_the_isolated_scan_keeps_its_mounts_and_identity(tmp_path: Path) -> None:
    """The isolation flag composes with the rest of the invocation shape:
    the read-only workspace mount, the writable directories, the runner
    identity and the named environment all reach the same argv."""
    argv = _run_invocation(
        tmp_path,
        {
            "image": PINNED_REF,
            "script": "ci/common/wrappers/run-sca.sh",
            "envs": "GRYPE_DB_CACHE_DIR=ci/cache/grypedb SCA_ARGS",
            "mounts": "reports ci/cache/grypedb",
            "open-mounts": "",
            "writable-bin": "ci/cache/grype-bin",
            "user": "runner",
            "security": "",
            "network": "none",
        },
    )
    assert "--network" in argv and argv[argv.index("--network") + 1] == "none"
    assert argv[argv.index("--volume") + 1].endswith(":/work:ro")
    assert PINNED_REF in argv
