"""The pipeline-path governance (design D4 of harden-pipeline-isolation):
the pipeline's own definition files are owner-governed. A committed
CODEOWNERS file at `.github/CODEOWNERS` (the one location both platforms
read) assigns owners to the pipeline-critical paths — both adapters'
definitions, the provider-agnostic core, and the guard and gate tests —
and this hermetic coverage check fails closed when a pipeline-critical
path has no owner entry, naming the path.

The check is pure data: the owners text and the critical-file list are
arguments, so the deliberately bad samples exercise the same function
that judges the committed file. GitHub's last-matching-pattern-wins
semantics are the parse rule.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODEOWNERS = REPO_ROOT / ".github" / "CODEOWNERS"

# The pipeline-critical homes: every file inside one of these prefixes is
# a pipeline definition, the provider-agnostic core the adapters call, or
# the guard and gate tests that enforce their contracts — its ownership is
# part of the supply chain's own governance.
CRITICAL_PREFIXES = (
    ".gitlab-ci.yml",
    "ci/gitlab/",
    "ci/common/",
    ".github/workflows/",
    ".github/actions/",
    ".github/scripts/",
    ".github/CODEOWNERS",
    "lefthook.yml",
    "test/gates/",
)

_EXAMPLE = """\
# The pipeline-critical paths (design D4 of harden-pipeline-isolation).
/.gitlab-ci.yml @woyuen
/ci/gitlab/ @woyuen
"""


def _critical_files() -> list[str]:
    """Every file under a critical prefix, and the critical entries that
    are themselves files."""
    files: list[str] = []
    for prefix in CRITICAL_PREFIXES:
        path = REPO_ROOT / prefix
        if path.is_file():
            files.append(prefix)
        else:
            for child in sorted(path.rglob("*")):
                if child.is_file() and "__pycache__" not in child.parts:
                    files.append(child.relative_to(REPO_ROOT).as_posix())
    return files


def _coverage_defects(owners_text: str, files: list[str]) -> list[str]:
    """Every critical path with no owner entry, under GitHub's
    last-matching-pattern-wins semantics: a matching pattern with at
    least one owner covers the path; a pattern matching but carrying no
    owner (the `@owner` list emptied) un-owns it."""
    rules: list[tuple[str, list[str]]] = []
    for line in owners_text.splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        fields = line.split()
        pattern, owners = fields[0], fields[1:]
        rules.append((pattern.lstrip("/"), owners))
    defects: list[str] = []
    for path in files:
        owner: list[str] | None = None
        for pattern, owners in rules:
            if _matches(pattern, path):
                owner = owners
        if owner is None:
            defects.append(f"no owner entry covers the pipeline-critical path '{path}'")
        elif not owner:
            defects.append(f"the pipeline-critical path '{path}' matches an entry with no owner")
    return defects


def _matches(pattern: str, path: str) -> bool:
    """A CODEOWNERS pattern matches a repo-relative path: a trailing `/`
    matches everything inside the directory, otherwise the pattern is the
    path itself (the two forms this file commits)."""
    if pattern.endswith("/"):
        return path.startswith(pattern) or path + "/" == pattern
    return path == pattern


def test_the_committed_file_has_no_coverage_defects() -> None:
    """The real-tree assertion (design D4): every pipeline-critical path
    has an owner entry."""
    assert _coverage_defects(CODEOWNERS.read_text(encoding="utf-8"), _critical_files()) == []


def test_a_critical_path_without_an_owner_entry_is_refused() -> None:
    """The deliberate bad sample (the fixture): a pipeline-critical path
    with no owner entry fails the check naming the path — the coverage is
    asserted offline, before any platform ever applies it."""
    text = _EXAMPLE.replace("/ci/gitlab/ @woyuen\n", "")
    defects = _coverage_defects(text, [".gitlab-ci.yml", "ci/gitlab/check.yml"])
    assert any("ci/gitlab/check.yml" in defect for defect in defects), defects


def test_an_entry_with_no_owner_is_refused() -> None:
    """The deliberate bad sample: a matching pattern whose owner list was
    emptied un-owns the path — the entry must be removed, not emptied."""
    text = _EXAMPLE.replace("/ci/gitlab/ @woyuen", "/ci/gitlab/")
    defects = _coverage_defects(text, ["ci/gitlab/check.yml"])
    assert any("no owner" in defect for defect in defects), defects


def test_the_last_matching_pattern_wins() -> None:
    """GitHub's semantics: a later, more specific pattern overrides an
    earlier one — and the override still has to carry an owner."""
    text = (
        "# fixture\n"
        "/ci/ @woyuen\n"
        "/ci/gitlab/ @woyuen @maintainers\n"
    )
    assert _coverage_defects(text, ["ci/gitlab/check.yml", "ci/common/gates/sast.py"]) == []
