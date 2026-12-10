"""Preparation for the SCA gate (design D1, D2, D4): validate every input,
compute the Grype argv, and write the contract dotenv consumed by the
ci/common/wrappers/run-sca.sh wrapper.

Fails closed, naming what is missing, before any tool runs: the grype-db
prefetch's published contract (the verified-database attestation, validated
instead of the database bytes), the committed VEX input and the blocking
severities. Every policy default (the blocking severities, the excluded
directories) is computed here — the wrapper holds none.

The scan target is the repository source in the clean checkout (measured on
the pinned Grype 0.122.1, recorded in the run-sca.sh header): one invocation
carries both the verdict (--fail-on) and the evidence (the two -o output
paths). The default directory cataloger misses package.json, so the contract
adds it through SYFT_SELECT_CATALOGERS (an environment value, not an argv
flag — grype has no cataloger flag of its own).
"""

from collections.abc import Mapping
from pathlib import Path

from gates.contracts import (
    GRYPE_SEVERITIES,
    ContractError,
    lowest_blocking,
    require_blocking_severities,
    require_grype_db_contract,
    require_vex_file,
    run_preparation,
    write_contract,
)

# Cataloger that reads package.json in a directory scan; reaches grype
# through SYFT_SELECT_CATALOGERS (measured on the pinned syft 1.57.2).
_SELECT_CATALOGERS = "+javascript-package-cataloger"

# Directories that are never repository source — version control internals,
# installed dependencies and package stores, the tooling caches and generated
# outputs, and the SCA job's own tool directories: the writable bin mount
# (ci/cache/grype-bin), the prefetched database (ci/cache/grypedb) and the release tarball
# cache (ci/cache/tarball-cache). Measured on the pinned Grype 0.122.1 (run of
# 2026-12-08): within `dir:.` the go-module binary cataloger reads the grype
# binary's linked modules, so an unexcluded ci/cache/grype-bin makes the gate block
# on its own scanner. One --exclude argument per directory, anchored to the
# scan root (grype's --exclude takes doublestar globs, measured on 0.122.1).
_EXCLUDED_DIRS = (
    ".git",
    "node_modules",
    ".pnpm-store",
    "ci/cache/semgrep-cache*",
    "dist",
    "coverage",
    "reports",
    "ci/cache/grype-bin",
    "ci/cache/grypedb",
    "ci/cache/tarball-cache",
)


def _require_database(env: Mapping[str, str]) -> str:
    """Require the prefetch job's variable to be set.

    The prefetched database's verified fact travels as the dotenv contract
    the grype-db job publishes (design D2); `prepare` validates the contract
    — one shared authority, `gates.contracts.require_grype_db_contract` —
    and never restores or downloads the database bytes; the execution job
    consumes them and still fails closed on a missing one.
    """
    cache_dir = env.get("GRYPE_DB_CACHE_DIR", "")
    if not cache_dir:
        raise ContractError("GRYPE_DB_CACHE_DIR is not set (the grype-db job sets it)")
    return cache_dir


def _blocking_severity(env: Mapping[str, str]) -> str:
    # The blocking list is a set: --fail-on takes its lowest severity, so a
    # CRITICAL,HIGH threshold fails on high and everything above it.
    return lowest_blocking(require_blocking_severities(env, known=GRYPE_SEVERITIES))


def _vex_file(env: Mapping[str, str]) -> str:
    """The committed OpenVEX statements, validated by the shared helper
    (`gates.contracts.require_vex_file` — one authority, design D4 of the
    degrease change)."""
    return require_vex_file(env)


def prepare(
    repo_root: Path, env: Mapping[str, str], contract_path: Path
) -> dict[str, str]:
    """Validate the SCA inputs and write the contract; return its values.

    Raises ContractError naming the offending input when the prefetch job's
    variables are missing, its published contract is missing or malformed
    (it must attest the verified database), the configured VEX_FILE is
    missing or unreadable, or the blocking severity list carries a severity
    the grype gate cannot apply.
    """
    _require_database(env)
    require_grype_db_contract(repo_root)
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
    return run_preparation("sca", prepare)


if __name__ == "__main__":
    raise SystemExit(main())
