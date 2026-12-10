"""The local gate entry (design D1): chains preparation, tool, and verdict
in one invocation, without job boundaries — the same steps the pipeline runs
in its preparation and execution jobs, with the same fail-closed messages.
Used by the lefthook hooks; the verdict is the tool's own exit code.

Runnable both as a module (python3 -m gates.local, tests and CI) and as a
script (python3 ci/common/gates/local.py, the hooks' invocation).

Usage: python3 -m gates.local GATE [ARGS...]
"""

import fnmatch
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

# Make the gate package importable when run as a plain script: sys.path[0]
# is then ci/common/gates, and the package needs its parent (ci/common)
# on the path.
_CI_DIR = Path(__file__).resolve().parents[1]
if str(_CI_DIR) not in sys.path:
    sys.path.insert(0, str(_CI_DIR))

_GATES = (
    "sast",
    "secrets",
    "sca",
    "iac",
    "docker-build",
    "docker-promote",
    "governance",
)

# The gate table (design D4 of the degrease change): one runner per gate,
# uniform in (repo_root, env); the hooks' two path-carrying entries (sast,
# secrets) close over the invocation's remaining arguments. The wrappers
# the other four drive accept no arguments, so nothing is forwarded.
Runners = dict[str, Callable[[Path, dict[str, str]], int]]


# The gate's own declared prose exclusion (design D8 of the degrease
# change): the argv's `--exclude *.md` applies only during target
# discovery, so a staged prose path passed explicitly would be scanned
# anyway. The local sast entry — the only caller that passes paths — drops
# prose before the targets are computed.
_PROSE = "*.md"


def _scannable(paths: list[str]) -> list[str]:
    return [path for path in paths if not fnmatch.fnmatch(path, _PROSE)]


def _run_sast(repo_root: Path, paths: list[str], env: dict[str, str]) -> int:
    from gates import sast

    staged = _scannable(paths)
    if paths and not staged:
        # The graceful-degradation precedent of ci/common/wrappers/baseline-commit.sh:
        # nothing scannable was staged, so the hook exits 0 naming it.
        print(
            "sast: nothing scannable was staged"
            f" (the gate's declared '{_PROSE}' exclusion covers every path)",
            file=sys.stderr,
        )
        return 0
    contract = sast.prepare(
        repo_root, env, repo_root / "reports" / "sast.env", paths=tuple(staged)
    )
    result = subprocess.run(
        [str(repo_root / "ci" / "common" / "wrappers" / "run-sast.sh")],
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
        [str(repo_root / "ci" / "common" / "wrappers" / "run-secrets.sh")],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_sca(repo_root: Path, env: dict[str, str]) -> int:
    from gates import sca

    contract = sca.prepare(repo_root, env, repo_root / "reports" / "sca.env")
    result = subprocess.run(
        [str(repo_root / "ci" / "common" / "wrappers" / "run-sca.sh")],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_iac(repo_root: Path, env: dict[str, str]) -> int:
    from gates import iac

    contract = iac.prepare(repo_root, env, repo_root / "reports" / "iac.env")
    result = subprocess.run(
        [str(repo_root / "ci" / "common" / "wrappers" / "run-iac.sh")],
        env={**env, **contract},
        check=False,
    )
    return result.returncode


def _run_docker_build(repo_root: Path, env: dict[str, str]) -> int:
    # The merged trivial pair (design D5): the wrapper guards its own
    # inputs fail-closed; no Python preparation exists for it.
    result = subprocess.run(
        [str(repo_root / "ci" / "common" / "wrappers" / "run-docker-build.sh")],
        env=env,
        check=False,
    )
    return result.returncode


def _run_docker_promote(repo_root: Path, env: dict[str, str]) -> int:
    # The merged trivial pair (design D5): the wrapper audits the evidence
    # set fail-closed before the copy; no Python preparation exists for it.
    result = subprocess.run(
        [str(repo_root / "ci" / "common" / "wrappers" / "run-docker-promote.sh")],
        env=env,
        check=False,
    )
    return result.returncode


def _run_governance(repo_root: Path, env: dict[str, str]) -> int:
    # The adapter governance gate (design D2 of harden-pipeline-isolation):
    # the same validation over the same committed data files the pipeline's
    # check-stage twins run; the verdict is the gate's own exit code.
    from gates import adapter_governance

    return adapter_governance.main()


def _runners(rest: list[str]) -> Runners:
    """The table for one invocation: the two hook entries carry the
    invocation's remaining arguments; the other five take none."""
    return {
        "sast": lambda repo_root, env: _run_sast(repo_root, rest, env),
        "secrets": lambda repo_root, env: _run_secrets(repo_root, rest, env),
        "sca": _run_sca,
        "iac": _run_iac,
        "docker-build": _run_docker_build,
        "docker-promote": _run_docker_promote,
        "governance": _run_governance,
    }


def main(argv: list[str]) -> int:
    if not argv:
        print(
            f"usage: python3 -m gates.local GATE [ARGS...] (gates: {_GATES})",
            file=sys.stderr,
        )
        return 2
    gate, *rest = argv
    repo_root = Path(__file__).resolve().parents[3]
    from gates.contracts import ContractError

    runner = _runners(rest).get(gate)
    if runner is None:
        print(
            f"unknown gate: '{gate}' (known gates: {', '.join(_GATES)})",
            file=sys.stderr,
        )
        return 2
    try:
        return runner(repo_root, dict(os.environ))
    except ContractError as error:
        # Same fail-closed message the pipeline preparation jobs print.
        print(f"{gate}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
