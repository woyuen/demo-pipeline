"""The Semgrep rule-set builder (design D1): resolve the rules revision,
fetch and extract the rules tarball into the shared cache, and filter it
into the single security rule set semgrep consumes.

Behavior is the ci/semgrep-rules.sh predecessor's, preserved exactly:
a pinned sha is used verbatim; a floating pin follows the upstream default
branch through a stamp refreshed at most every TTL_DAYS days; a corrupt
stamp is treated as no stamp; every failure exits non-zero naming the
prerequisite. Progress goes to stderr; stdout is the filtered rules.json
path — the contract ci/run-sast.sh consumes.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import sys
import tarfile
import time
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from gates.contracts import ContractError, require_git_sha, write_contract

# The floating pin's freshness window, in days (the predecessor's TTL_DAYS).
TTL_DAYS = 3

_LIST_ENTRY = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=(.*)")
_SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
_GITHUB_PREFIX = "https://github.com/"


class RulesError(Exception):
    """The rule set cannot be built; the message names the prerequisite."""


@dataclass(frozen=True)
class RulesConfig:
    """The rules source, from the single ci/semgrep-rules.list pin file."""

    repo: str
    sha: str
    groups: tuple[str, ...]
    technologies: tuple[str, ...]

    @classmethod
    def load(cls, path: Path) -> RulesConfig:
        """Parse the KEY=VALUE pin file, failing closed on a malformed entry."""
        if not path.is_file():
            raise RulesError(f"missing rules configuration: {path}")
        entries: dict[str, str] = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            match = _LIST_ENTRY.match(line)
            if match is None:
                raise RulesError(f"malformed entry in {path}: '{line}'")
            entries[match.group(1)] = match.group(2).strip().strip('"')
        repo = entries.get("SEMGREP_RULES_REPO", "")
        if not repo.startswith("https://"):
            raise RulesError(
                f"malformed SEMGREP_RULES_REPO in {path}: '{repo}'"
                " (expected an https:// URL)"
            )
        groups = tuple(entries.get("SEMGREP_RULES_GROUPS", "").split())
        technologies = tuple(entries.get("SEMGREP_RULES_TECHNOLOGIES", "").split())
        if not groups:
            raise RulesError(f"missing SEMGREP_RULES_GROUPS in {path}")
        if not technologies:
            raise RulesError(f"missing SEMGREP_RULES_TECHNOLOGIES in {path}")
        sha = entries.get("SEMGREP_RULES_SHA", "")
        if sha:
            try:
                sha = require_git_sha("SEMGREP_RULES_SHA", sha)
            except ContractError as error:
                raise RulesError(f"malformed SEMGREP_RULES_SHA in {path}: {error}") from error
        return cls(repo=repo, sha=sha, groups=groups, technologies=technologies)


def api_url(repo: str) -> str:
    """The default-branch commit API for the rules repository."""
    if not repo.startswith(_GITHUB_PREFIX):
        raise RulesError(
            f"unsupported rules repository '{repo}'"
            f" (expected {_GITHUB_PREFIX}<owner>/<repo>)"
        )
    owner_repo = repo[len(_GITHUB_PREFIX) :].strip("/")
    return f"https://api.github.com/repos/{owner_repo}/commits/main"


def _stamp_sha(stamp: Path) -> str | None:
    """The cached revision, or None when the stamp is missing or corrupt."""
    try:
        content = stamp.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return content if _SHA_PATTERN.fullmatch(content) else None


FetchMeta = Callable[[str], Mapping[str, object]]


def resolve_revision(
    config: RulesConfig,
    cache_root: Path,
    now: float,
    fetch_meta: FetchMeta,
) -> tuple[str, str]:
    """The rules revision to build: ``(sha, version)``.

    A pinned sha is used verbatim. A floating pin reuses the cached sha while
    the stamp is younger than TTL_DAYS days, and otherwise refreshes it
    through the injected fetcher — writing the new stamp and a stderr note —
    or fails closed naming the source when the fetch fails.
    """
    if config.sha:
        return config.sha, "pinned"

    stamp = cache_root / "latest.sha"
    if stamp.is_file():
        cached = _stamp_sha(stamp)
        if cached is not None:
            age = now - stamp.stat().st_mtime
            if age < TTL_DAYS * 86_400:
                return cached, "cached"

    url = api_url(config.repo)
    try:
        meta = fetch_meta(url)
        sha = str(meta["sha"])
        version = str(meta["commit"]["committer"]["date"])
    except OSError as error:
        raise RulesError(
            f"rules: unreachable rules source ({urlparse(url).hostname})"
            f" and no fresh cache: {error}"
        ) from error
    except (ValueError, KeyError, TypeError) as error:
        raise RulesError(
            f"rules: malformed rules metadata from {url}: {error}"
        ) from error
    if not _SHA_PATTERN.fullmatch(sha):
        raise RulesError(f"rules: malformed rules metadata from {url}: bad sha '{sha}'")

    stamp.write_text(sha + "\n", encoding="utf-8")
    print(f"rules: resolved default branch to {sha} ({version})", file=sys.stderr)
    return sha, version


# --- the security filter ------------------------------------------------------


def filter_rules(
    cache: Path, technologies: Iterable[str]
) -> tuple[list[dict[str, object]], int]:
    """Filter the extracted rules into the security set for this stack.

    The predecessor's embedded heredoc, as pure functions: every
    security-category rule matching the technology allowlist survives,
    whatever its severity (the blocking decision is the gate's ``--error``
    option, never the config). Rules declaring no technology are kept;
    duplicate rule ids are disambiguated deterministically; unparsable files
    are skipped with a stderr note. Returns the kept rules and the total
    number of rules parsed.
    """
    import yaml

    allowed = {
        token.strip()
        for token in " ".join(technologies).replace(",", " ").split()
        if token.strip()
    }
    rules: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    total = 0
    groups = sorted(p for p in cache.iterdir() if p.is_dir())
    for group in groups:
        for src in sorted(group.rglob("*.y*ml")):
            try:
                data = yaml.safe_load(src.read_text(encoding="utf-8"))
            except yaml.YAMLError as error:
                print(f"rules: skipping unparsable {src}: {error}", file=sys.stderr)
                continue
            if not isinstance(data, dict) or not data.get("rules"):
                continue
            for rule in data["rules"]:
                total += 1
                meta = rule.get("metadata") or {}
                technology = meta.get("technology") or []
                if isinstance(technology, str):
                    technology = [technology]
                tech_ok = not technology or bool(set(map(str, technology)) & allowed)
                if not tech_ok or meta.get("category") != "security":
                    # Non-security rules (dockerfile quality lint, correctness,
                    # the rules repository's own example fixtures) stay out of
                    # a security gate entirely.
                    continue
                # The repository ships different patterns under the same rule
                # id (e.g. jose vs jsonwebtoken variants); semgrep would
                # silently drop duplicates, so disambiguate deterministically.
                rule_id = rule["id"]
                if rule_id in seen_ids:
                    suffix = 2
                    while f"{rule_id}.{suffix}" in seen_ids:
                        suffix += 1
                    rule_id = f"{rule_id}.{suffix}"
                seen_ids.add(rule_id)
                rule["id"] = rule_id
                rules.append(rule)
    return rules, total


def write_rules_json(
    cache: Path, filtered: list[dict[str, object]], total: int
) -> Path:
    """Write the merged rules.json, failing closed on an empty result.

    JSON loads far faster than YAML inside semgrep; one merged file keeps the
    scan to a single --config argument, identical in every mode.
    """
    out = cache / "rules.json"
    out.write_text(json.dumps({"rules": filtered}, separators=(",", ":")))
    print(f"rules: filtered {total} rules -> {len(filtered)} (JSON)", file=sys.stderr)
    if not filtered:
        raise RulesError("rules: no rule matched; adjust groups/technologies")
    return out


# --- the build flow and its entry ---------------------------------------------


def build_rule_set(
    config: RulesConfig,
    cache_root: Path,
    now: float,
    fetch_meta: FetchMeta,
    fetch: FetchBytes,
) -> Path:
    """The whole builder: resolve, reuse or fetch-extract-filter, stamp.

    A complete cache entry (``.ok`` plus ``rules.json``) is reused as is —
    an entry from the earlier two-set layout lacks rules.json and is
    rebuilt. Returns the filtered rules.json path for ci/run-sast.sh.
    """
    cache_root.mkdir(parents=True, exist_ok=True)
    sha, version = resolve_revision(config, cache_root, now, fetch_meta)
    cache = cache_root / sha
    if (cache / ".ok").is_file() and (cache / "rules.json").is_file():
        return cache / "rules.json"
    digest = fetch_and_extract(config, cache_root, sha, fetch)
    filtered, total = filter_rules(cache, config.technologies)
    write_rules_json(cache, filtered, total)
    write_stamp(cache, sha, version, digest, config, now)
    return cache / "rules.json"


def _urllib_fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:
        return response.read()


def _urllib_fetch_meta(url: str) -> Mapping[str, object]:
    return json.loads(_urllib_fetch(url).decode(encoding="utf-8"))


def main() -> int:
    """The wrapper's entry: stdout is the rules.json path, exit codes are
    the verdict; progress and failures go to stderr."""
    repo_root = Path(__file__).resolve().parents[2]
    cache_root = repo_root / ".semgrep-cache" / "semgrep-rules"
    try:
        config = RulesConfig.load(repo_root / "ci" / "semgrep-rules.list")
        rules_json = build_rule_set(
            config, cache_root, time.time(), _urllib_fetch_meta, _urllib_fetch
        )
    except RulesError as error:
        print(str(error), file=sys.stderr)
        return 1
    except ModuleNotFoundError as error:
        # The filter needs PyYAML; locally it comes from requirements.txt.
        print(
            f"rules: cannot build the rule set ({error.name} is not installed;"
            " install the pinned requirements.txt)",
            file=sys.stderr,
        )
        return 1
    print(rules_json)
    return 0


# --- fetch, extract, and stamp ------------------------------------------------

FetchBytes = Callable[[str], bytes]


def fetch_and_extract(
    config: RulesConfig,
    cache_root: Path,
    sha: str,
    fetch: FetchBytes,
) -> str:
    """Download the rules tarball and extract the configured groups.

    The cache entry is rebuilt from scratch (a stale entry is replaced), the
    staging tarball is removed after extraction, and the tarball's sha256
    digest is returned for the ``.ok`` stamp. Fails closed naming the source
    when the download fails and naming the group when the tarball lacks one.
    """
    url = f"{config.repo}/archive/{sha}.tar.gz"
    try:
        tarball_bytes = fetch(url)
    except OSError as error:
        raise RulesError(
            f"rules: unreachable rules source ({config.repo}) for {sha}: {error}"
        ) from error

    digest = hashlib.sha256(tarball_bytes).hexdigest()
    staging = cache_root / "download.tar.gz"
    staging.write_bytes(tarball_bytes)
    cache = cache_root / sha
    if cache.exists():
        shutil.rmtree(cache)
    cache.mkdir(parents=True)

    allowed = set(config.groups)
    prefix = f"semgrep-rules-{sha}"
    try:
        with tarfile.open(fileobj=io.BytesIO(tarball_bytes), mode="r:gz") as tar:
            for member in tar.getmembers():
                parts = member.name.split("/")
                if len(parts) < 3 or parts[0] != prefix or parts[1] not in allowed:
                    continue
                if ".." in parts or member.name.startswith("/"):
                    raise RulesError(f"rules: escaping tarball member: {member.name}")
                if not member.isfile():
                    continue
                target = cache.joinpath(*parts[1:])
                if target.exists():
                    raise RulesError(
                        f"rules: duplicate tarball member: {member.name}"
                    )
                target.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:  # pragma: no cover - isfile members extract
                    raise RulesError(f"rules: unreadable tarball member: {member.name}")
                target.write_bytes(source.read())
    finally:
        staging.unlink(missing_ok=True)

    for group in config.groups:
        if not (cache / group).is_dir():
            raise RulesError(f"rules: group '{group}' not found in {sha}")
    return digest


def write_stamp(
    cache: Path,
    sha: str,
    version: str,
    tarball_sha256: str,
    config: RulesConfig,
    now: float,
) -> None:
    """Write the ``.ok`` stamp, byte-compatible with the predecessor's fields.

    Existing caches stay valid across the migration: the fields and their
    order (``sha``, ``version``, ``tarball_sha256``, ``groups``,
    ``technologies``, ``fetched``) are unchanged.
    """
    fetched = datetime.fromtimestamp(now, tz=UTC).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    write_contract(
        cache / ".ok",
        {
            "sha": sha,
            "version": version,
            "tarball_sha256": tarball_sha256,
            "groups": " ".join(config.groups),
            "technologies": " ".join(config.technologies),
            "fetched": fetched,
        },
    )


if __name__ == "__main__":
    raise SystemExit(main())
