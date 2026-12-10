"""Contract primitives shared by the gate preparations (design D2, D7).

A contract is a dotenv file of single-line KEY=VALUE pairs (the
pipeline-contracts spec): it is data, never executed, and carries no
secrets. The writer validates before it writes and fails closed, naming the
offending key.
"""

import os
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

# Contract keys become job variables: dotenv variable naming only.
_KEY_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# An immutable image identity: a tag plus a sha256 digest
# (`...:tag@sha256:<64 lowercase hex>`), matching the digest guard (D10).
_DIGEST_PATTERN = re.compile(r":[^/@\s]+@sha256:[0-9a-f]{64}$")

# A git object id (the shortest useful abbreviation to a full sha256).
_SHA_PATTERN = re.compile(r"[0-9a-f]{7,64}")

# A bare sha256 digest, as the build handoff records it.
_SHA256_VALUE = re.compile(r"sha256:[0-9a-f]{64}")

# The grype-db prefetch's published contract (design D2 of the degrease
# change): the verified-fact attestation the consuming preparations validate
# instead of the database bytes. Single-line KEY=VALUE data, never secret.
GRYPE_DB_CONTRACT = Path("reports/grype-db-ok.env")

# Severity vocabularies. The trivy-style set is what a blocking threshold
# written for the configuration scan may name; the grype set is narrower —
# grype's --fail-on has no UNKNOWN value, so a threshold naming it cannot be
# honored and must fail closed instead (D2: one shared threshold, three
# gates, each preparation validating it against its own tool's vocabulary).
TRIVY_SEVERITIES = ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL")
GRYPE_SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
_BLOCKING_RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
_DEFAULT_BLOCKING = "CRITICAL,HIGH"


class ContractError(Exception):
    """A contract key or value is invalid; the message names the offending key."""


def write_contract(path: Path, values: Mapping[str, str]) -> None:
    """Write ``values`` as single-line KEY=VALUE lines, or fail writing nothing.

    Raises ContractError naming the offending key when a key is not a valid
    environment-variable name or a value would span more than one line;
    every pair is validated before the file is touched.
    """
    lines: list[str] = []
    for key, value in values.items():
        if not _KEY_PATTERN.fullmatch(key):
            raise ContractError(f"invalid contract key: '{key}'")
        if "\n" in value or "\r" in value:
            raise ContractError(f"contract value for '{key}' would contain a line break")
        lines.append(f"{key}={value}\n")
    path.write_text("".join(lines), encoding="utf-8")


def require_image_ref(ref: str, label: str | None = None) -> None:
    """Require ``ref`` to be an immutable image identity: tag plus sha256 digest.

    Raises ContractError naming the reference — or ``label`` when given —
    when it is empty, a bare or floating tag, an unresolved ``${...}``
    placeholder, a digest without a tag, or otherwise malformed (the
    successor of lib.sh's require_digest, design D10). A valid reference
    passes unchanged.
    """
    if not ref:
        raise ContractError(f"missing pinned image: {label}" if label else "missing pinned image reference")
    if "${" in ref:
        if label:
            raise ContractError(f"unresolved pinned image for {label}: '{ref}'")
        raise ContractError(f"unresolved image reference: '{ref}'")
    if not _DIGEST_PATTERN.search(ref):
        who = f"{label}: '{ref}'" if label else f"'{ref}'"
        raise ContractError(
            f"malformed pinned image for {who}"
            " (expected ...:tag@sha256:<64 hex>, bare tags are rejected)"
        )


def require_git_sha(name: str, value: str) -> str:
    """Require ``value`` to look like a git object id and return it.

    Raises ContractError naming ``name`` otherwise: a baseline commit id
    reaches a scanner's command line, and anything that is not an object id
    would silently change the scan scope.
    """
    trimmed = value.strip()
    if not trimmed or not _SHA_PATTERN.fullmatch(trimmed):
        raise ContractError(f"malformed {name}: '{value}' (expected a git object id)")
    return trimmed


def resolve_baseline(name: str, value: str) -> str | None:
    """Resolve a diff-scan baseline: an absent value resolves to ``None``.

    An empty or all-zero value means the platform provided no usable diff
    base (the build-toolchain spec: an all-zero commit id is never a
    baseline), so the caller scans everything; anything else must be a git
    object id (require_git_sha names the key otherwise). The returned id
    reaches the scanner's command line unchanged.
    """
    trimmed = value.strip()
    if not trimmed or set(trimmed) == {"0"}:
        return None
    return require_git_sha(name, trimmed)


def require_sha256_digest(name: str, value: str) -> str:
    """Require ``value`` to be a bare sha256 digest and return it.

    Raises ContractError naming ``name`` otherwise: a digest recorded by one
    job and consumed by another (the build handoff) must be the exact
    immutable identity the registry retained, never a tag.
    """
    trimmed = value.strip()
    if not _SHA256_VALUE.fullmatch(trimmed):
        raise ContractError(
            f"malformed {name}: '{value}'"
            " (expected sha256:<64 hex>; a bare or floating tag is never accepted)"
        )
    return trimmed


def require_blocking_severities(
    env: Mapping[str, str],
    known: tuple[str, ...] = TRIVY_SEVERITIES,
    name: str = "SCAN_BLOCKING_SEVERITY",
    default: str = _DEFAULT_BLOCKING,
) -> list[str]:
    """The shared blocking threshold as a validated severity-token list.

    A comma-separated list of severity names (the default CRITICAL,HIGH).
    Raises ContractError naming the variable when the list is empty or
    carries a severity outside ``known`` — a typo would silently change the
    gate's threshold.
    """
    raw = env.get(name, default)
    tokens = [token.strip() for token in raw.split(",") if token.strip()]
    if not tokens:
        raise ContractError(f"malformed {name}: '{raw}'")
    for token in tokens:
        if token not in known:
            raise ContractError(
                f"malformed {name}: '{token}' in '{raw}'"
                f" (known severities: {', '.join(known)})"
            )
    return tokens


def require_vex_file(env: Mapping[str, str]) -> str:
    """The committed OpenVEX statements' path, validated fail-closed.

    One authority for the three identical checks the sca, vex and sign
    preparations carried (design D4 of the degrease change). Raises
    ContractError naming VEX_FILE when the variable is missing or the file
    is not a readable regular file.
    """
    vex = env.get("VEX_FILE", "")
    if not vex:
        raise ContractError(
            "VEX_FILE is not set (the job sets it to the committed statements)"
        )
    if not Path(vex).is_file() or not os.access(vex, os.R_OK):
        raise ContractError(f"VEX_FILE '{vex}' does not exist or is unreadable")
    return vex


def require_grype_db_contract(repo_root: Path) -> None:
    """Require the grype-db prefetch's published contract to attest success.

    One authority for the database check both consuming preparations shared
    (design D2): the contract is single-line ``KEY=VALUE`` data carrying
    exactly ``GRYPE_DB_OK=true``, written by the same prefetch job that
    verified the database. Raises ContractError naming the contract when it
    is missing, unreadable, or does not attest exactly that fact — the
    preparation never restores or downloads the database bytes itself; the
    execution job consumes them and still fails closed on a missing one.
    """
    path = repo_root / GRYPE_DB_CONTRACT
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ContractError(
            f"missing or unreadable grype-db contract '{path}'"
            " (the grype-db job publishes reports/grype-db-ok.env)"
        )
    lines = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if lines != ["GRYPE_DB_OK=true"]:
        raise ContractError(
            f"malformed grype-db contract '{path}'"
            " (expected single-line GRYPE_DB_OK=true)"
        )


def run_preparation(label: str, prepare: Callable[..., dict[str, str]]) -> int:
    """The shared CI preparation entry (design D4 of the degrease change).

    One owner of the CLI shape every copied ``main()`` block repeated: the
    repository root, the injected environment, the module's contract path
    under ``reports/``, and the fail-closed mapping — a ContractError is
    printed as ``<label>: <error>`` to stderr and exits 1. ``prepare`` is
    the module's ``prepare`` (or a mode-dispatching wrapper, as
    ``gates.supply_chain`` composes); its keyword arguments are the
    preparation's own.
    """
    repo_root = Path(__file__).resolve().parents[2]
    try:
        prepare(repo_root, dict(os.environ), repo_root / "reports" / f"{label}.env")
    except ContractError as error:
        print(f"{label}: {error}", file=sys.stderr)
        return 1
    return 0


def lowest_blocking(tokens: list[str]) -> str:
    """The lowest severity of a blocking set: the grype ``--fail-on`` value.

    A CRITICAL,HIGH threshold fails on high and everything above it.
    """
    return min(tokens, key=_BLOCKING_RANK.__getitem__).lower()
