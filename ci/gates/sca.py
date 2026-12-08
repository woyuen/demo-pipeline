"""Preparation for the SCA gate (design D1, D2, D4): validate every input,
compute the Grype argv, and write the contract dotenv consumed by the
ci/run-sca.sh wrapper.

Fails closed, naming what is missing, before any tool runs: the prefetched
grype-db (validated like the matcher preparation does), the committed VEX
input and the blocking severities. Every policy default (the blocking
severities, the excluded directories) is computed here — the wrapper holds
none.

The scan target is the repository source in the clean checkout (measured on
the pinned Grype 0.122.1, recorded in the run-sca.sh header): one invocation
carries both the verdict (--fail-on) and the evidence (the two -o output
paths). The default directory cataloger misses package.json, so the contract
adds it through SYFT_SELECT_CATALOGERS (an environment value, not an argv
flag — grype has no cataloger flag of its own).
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    GRYPE_SEVERITIES,
    ContractError,
    lowest_blocking,
    require_blocking_severities,
    write_contract,
)

# Cataloger that reads package.json in a directory scan; reaches grype
# through SYFT_SELECT_CATALOGERS (measured on the pinned syft 1.57.2).
_SELECT_CATALOGERS = "+javascript-package-cataloger"

# Directories that are never repository source — version control internals,
# installed dependencies and package stores, the tooling caches and generated
# outputs, and the SCA job's own tool directories: the writable bin mount
# (.grype-bin), the prefetched database (.grypedb) and the release tarball
# cache (.tarball-cache). Measured on the pinned Grype 0.122.1 (run of
# 2026-12-08): within `dir:.` the go-module binary cataloger reads the grype
# binary's linked modules, so an unexcluded .grype-bin makes the gate block
# on its own scanner. One --exclude argument per directory, anchored to the
# scan root (grype's --exclude takes doublestar globs, measured on 0.122.1).
_EXCLUDED_DIRS = (
    ".git",
    "node_modules",
    ".pnpm-store",
    ".semgrep-cache*",
    "dist",
    "coverage",
    "reports",
    ".grype-bin",
    ".grypedb",
    ".tarball-cache",
)


def _require_database(env: Mapping[str, str]) -> str:
    cache_dir = env.get("GRYPE_DB_CACHE_DIR", "")
    if not cache_dir:
        raise ContractError("GRYPE_DB_CACHE_DIR is not set (the grype-db job sets it)")
    path = Path(cache_dir)
    if not path.is_dir() or not any(path.iterdir()):
        raise ContractError(
            f"no prefetched vulnerability database in '{cache_dir}'"
            " (grype-db must prefetch it first)"
        )
    return cache_dir


def _blocking_severity(env: Mapping[str, str]) -> str:
    # The blocking list is a set: --fail-on takes its lowest severity, so a
    # CRITICAL,HIGH threshold fails on high and everything above it.
    return lowest_blocking(require_blocking_severities(env, known=GRYPE_SEVERITIES))


def _vex_file(env: Mapping[str, str]) -> str:
    vex = env.get("VEX_FILE", "")
    if not vex:
        raise ContractError("VEX_FILE is not set (the job sets it to the committed statements)")
    if not Path(vex).is_file() or not os.access(vex, os.R_OK):
        raise ContractError(f"VEX_FILE '{vex}' does not exist or is unreadable")
    return vex


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the SCA inputs and write the contract; return its values.

    Raises ContractError naming the offending input when the prefetched
    database is absent, the configured VEX_FILE is missing or unreadable, or
    the blocking severity list carries a severity the grype gate cannot
    apply.
    """
    _require_database(env)
    severity = _blocking_severity(env)
    vex = _vex_file(env)
    excludes = " ".join(f"--exclude ./{directory}/**" for directory in _EXCLUDED_DIRS)
    values = {
        # The complete argv: the scan target, the threshold from the shared
        # blocking severities, the committed VEX input, the excluded
        # directories, and both output paths (the one invocation carries the
        # verdict and the evidence; measured on the pinned Grype).
        "SCA_ARGS": (
            "dir:."
            f" --fail-on {severity}"
            f" --vex {vex}"
            f" {excludes}"
            " -o json=reports/grype-sca.json"
            " -o sarif=reports/grype-sca.sarif"
        ),
        "SCA_SELECT_CATALOGERS": _SELECT_CATALOGERS,
    }
    contract_path.parent.mkdir(parents=True, exist_ok=True)
    write_contract(contract_path, values)
    return values


def main() -> int:
    """The CI preparation entry: validate and write reports/sca.env."""
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(repo_root, dict(os.environ), repo_root / "reports" / "sca.env")
    except ContractError as error:
        print(f"sca: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
