"""The local gate entry (design D1): chains preparation, tool, and verdict
in one invocation, without job boundaries — the same steps the pipeline runs
in its preparation and execution jobs, with the same fail-closed messages.
Used by the lefthook hooks; the verdict is the tool's own exit code.

Runnable both as a module (python3 -m gates.local, tests and CI) and as a
script (python3 ci/gates/local.py, the hooks' invocation).

Usage: python3 -m gates.local GATE [ARGS...]
"""

import os
import subprocess
import sys
from pathlib import Path

# Make the gate package importable when run as a plain script: sys.path[0]
# is then ci/gates, and the package needs its parent (ci/) on the path.
_CI_DIR = Path(__file__).resolve().parents[1]
if str(_CI_DIR) not in sys.path:
    sys.path.insert(0, str(_CI_DIR))

_GATES = (
    "sast",
    "secrets",
    "sca",
    "iac",
    "container-scan",
    "docker-build",
    "docker-promote",
)


def _run_sast(repo_root: Path, paths: list[str], env: dict[str, str]) -> int:
    from gates import sast

    contract = sast.prepare(
        repo_root, env, repo_root / "reports" / "sast.env", paths=tuple(paths)
    )
    result = subprocess.run(
        [str(repo_root / "ci" / "run-sast.sh")],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_secrets(repo_root: Path, paths: list[str], env: dict[str, str]) -> int:
    from gates import secrets

    contract = secrets.prepare(
        repo_root,
        env,
        repo_root / "reports" / "secrets.env",
        staged="--staged" in paths,
    )
    result = subprocess.run(
        [str(repo_root / "ci" / "run-secrets.sh")],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_sca(repo_root: Path, paths: list[str], env: dict[str, str]) -> int:
    from gates import sca

    contract = sca.prepare(repo_root, env, repo_root / "reports" / "sca.env")
    result = subprocess.run(
        [str(repo_root / "ci" / "run-sca.sh"), *paths],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_iac(repo_root: Path, paths: list[str], env: dict[str, str]) -> int:
    from gates import iac

    contract = iac.prepare(repo_root, env, repo_root / "reports" / "iac.env")
    result = subprocess.run(
        [str(repo_root / "ci" / "run-iac.sh"), *paths],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_container_scan(
    repo_root: Path, paths: list[str], env: dict[str, str]
) -> int:
    from gates import container_scan

    contract = container_scan.prepare(
        repo_root, env, repo_root / "reports" / "container-scan.env"
    )
    result = subprocess.run(
        [str(repo_root / "ci" / "run-container-scan.sh"), *paths],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_docker_build(
    repo_root: Path, paths: list[str], env: dict[str, str]
) -> int:
    from gates import docker_build

    contract = docker_build.prepare(
        repo_root, env, repo_root / "reports" / "docker-build.env"
    )
    result = subprocess.run(
        [str(repo_root / "ci" / "run-docker-build.sh"), *paths],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_docker_promote(
    repo_root: Path, paths: list[str], env: dict[str, str]
) -> int:
    from gates import docker_promote

    contract = docker_promote.prepare(
        repo_root, env, repo_root / "reports" / "docker-promote.env"
    )
    result = subprocess.run(
        [str(repo_root / "ci" / "run-docker-promote.sh"), *paths],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def main(argv: list[str]) -> int:
    if not argv:
        print(
            f"usage: python3 -m gates.local GATE [ARGS...] (gates: {_GATES})",
            file=sys.stderr,
        )
        return 2
    gate, *rest = argv
    repo_root = Path(__file__).resolve().parents[2]
    from gates.contracts import ContractError

    try:
        if gate == "sast":
            return _run_sast(repo_root, rest, dict(os.environ))
        if gate == "secrets":
            return _run_secrets(repo_root, rest, dict(os.environ))
        if gate == "sca":
            return _run_sca(repo_root, rest, dict(os.environ))
        if gate == "iac":
            return _run_iac(repo_root, rest, dict(os.environ))
        if gate == "container-scan":
            return _run_container_scan(repo_root, rest, dict(os.environ))
        if gate == "docker-build":
            return _run_docker_build(repo_root, rest, dict(os.environ))
        if gate == "docker-promote":
            return _run_docker_promote(repo_root, rest, dict(os.environ))
    except ContractError as error:
        # Same fail-closed message the pipeline preparation jobs print.
        print(f"{gate}: {error}", file=sys.stderr)
        return 1
    print(
        f"unknown gate: '{gate}' (known gates: {', '.join(_GATES)})",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
