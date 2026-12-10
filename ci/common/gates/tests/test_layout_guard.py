"""The layout guard: the three-role adapter boundary as a checked tree
invariant (design D6 of the reorganize-ci-layout change).

The provider-agnostic core lives under `ci/common/` and speaks to no
provider; the GitLab adapter (the job modules, the local emulation entry)
lives under `ci/gitlab/`; the GitHub-coupled plumbing (the contract loader,
the transient-artifact prune) lives under `.github/scripts/`. The guard
parses the tree, executes nothing, and is deterministic by construction:
`layout_violations()` lists every way a tree breaks the layout, each
violation naming the offending path.
"""

import re
import shutil
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[4]

# The provider mechanisms a `ci/common/` file must never reference (the
# sharpened Provider adapter boundary scenario): a GitHub runner
# environment file, the `gh` CLI, a provider emulator.
_PROVIDER_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("the GitHub environment file", re.compile(r"\bGITHUB_ENV\b")),
    ("the gh CLI", re.compile(r"\bgh\b")),
    ("the provider emulator", re.compile(r"\bgitlab-ci-local\b")),
)

# The four homes of the provider-agnostic core (design D3), and the tests
# home beside them (the suite's home inside the package it tests).
_COMMON_HOMES = ("gates", "semgrep", "tools", "wrappers")
_TESTS_HOME = "tests"

# The GitHub-coupled scripts: they live in the GitHub adapter's plumbing
# home, never in the shared tree.
_GITHUB_SCRIPTS = ("load-contract.sh", "run-prune-transients.sh")


def layout_violations(root: Path) -> list[str]:
    """Every way the tree under `root` breaks the three-role layout, one
    violation per offense, each naming the offending path."""
    violations: list[str] = []
    ci = root / "ci"
    common = ci / "common"

    # The provider-agnostic core: the four homes, the shared transient
    # artifact classification, and no provider mechanism in any of them.
    # The package's tests home is exempt from the pattern scan: the tests'
    # subject matter IS the provider plumbing (they stub the emulator, the
    # environment file, the CLI), so their text naming those mechanisms is
    # the contract, not a violation — the scan judges the shipped modules.
    if not common.is_dir():
        violations.append("missing home: ci/common/")
    else:
        for home in _COMMON_HOMES:
            if not (common / home).is_dir():
                violations.append(f"missing home: ci/common/{home}/")
        if not (common / "transient-artifacts.list").is_file():
            violations.append("missing home: ci/common/transient-artifacts.list")
        for path in sorted(
            p for p in common.rglob("*") if p.is_file() and _TESTS_HOME not in p.parts
        ):
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            rel = path.relative_to(root).as_posix()
            for mechanism, pattern in _PROVIDER_PATTERNS:
                if pattern.search(text):
                    violations.append(
                        f"provider mechanism ({mechanism}) in the shared tree: {rel}"
                    )

    # The GitLab adapter home: the job modules and the local emulation
    # entry; no GitLab module left under ci/templates/.
    if not (ci / "gitlab").is_dir():
        violations.append("missing home: ci/gitlab/")
    templates = ci / "templates"
    if templates.is_dir():
        for path in sorted(templates.rglob("*")):
            violations.append(
                f"GitLab module outside ci/gitlab/: {path.relative_to(root).as_posix()}"
            )

    # The GitHub adapter's plumbing home: the contract loader and the
    # transient-artifact prune.
    for name in _GITHUB_SCRIPTS:
        if not (root / ".github" / "scripts" / name).is_file():
            if (ci / name).is_file():
                violations.append(
                    f"GitHub-coupled script under the shared tree: ci/{name}"
                )
            else:
                violations.append(f"missing home: .github/scripts/{name}")

    # The shared tree's root carries nothing itself: every entry under ci/
    # belongs to one of the three homes — the two code homes (the
    # provider-agnostic core and the GitLab adapter) and the state home
    # (ci/cache, the gitignored runtime state the adapters' cache blocks,
    # the workflows' mounts and the tools' cache_dir settings point into;
    # it carries no committed code, so nothing is scanned inside it).
    if ci.is_dir():
        for path in sorted(ci.iterdir()):
            rel = path.relative_to(root).as_posix()
            if path.is_file():
                violations.append(f"loose file under ci/: {rel}")
            elif path.name not in ("common", "gitlab", "cache"):
                violations.append(f"stray directory under ci/: {rel}")
    return violations


def _write(path: Path, content: str = "x\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _conforming_tree(root: Path) -> None:
    """The three homes populated: the provider-agnostic core with its four
    homes and the shared classification, the GitLab adapter, and the
    GitHub adapter's plumbing."""
    _write(root / "ci" / "common" / "gates" / "sast.py")
    _write(root / "ci" / "common" / "semgrep" / "pipeline-images.yml")
    _write(root / "ci" / "common" / "tools" / "lib.sh")
    _write(root / "ci" / "common" / "wrappers" / "run-sast.sh")
    _write(root / "ci" / "common" / "transient-artifacts.list")
    _write(root / "ci" / "gitlab" / "check.yml")
    _write(root / "ci" / "gitlab" / "local-gitlab.sh")
    _write(root / ".github" / "scripts" / "load-contract.sh")
    _write(root / ".github" / "scripts" / "run-prune-transients.sh")


def test_a_tests_home_naming_the_provider_mechanisms_conforms(
    tmp_path: Path,
) -> None:
    """The tests home inside the package is exempt from the provider-
    pattern scan (its subject matter is the provider plumbing it stubs):
    a test file naming every mechanism produces no violation, while the
    same text in a shipped module still does."""
    _conforming_tree(tmp_path)
    _write(
        tmp_path / "ci" / "common" / "gates" / "tests" / "test_probe.py",
        'GITHUB_ENV gh gitlab-ci-local\n',
    )
    assert layout_violations(tmp_path) == []
    _write(tmp_path / "ci" / "common" / "gates" / "probe.py", 'GITHUB_ENV\n')
    violations = layout_violations(tmp_path)
    assert violations == [
        (
            "provider mechanism (the GitHub environment file) in the shared"
            " tree: ci/common/gates/probe.py"
        )
    ]


def test_a_conforming_tree_has_no_violations(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    assert layout_violations(tmp_path) == []


def test_a_github_env_writer_under_the_shared_tree_fails(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    _write(
        tmp_path / "ci" / "common" / "wrappers" / "run-github.sh",
        'printf "X=1\\n" >>"$GITHUB_ENV"\n',
    )
    violations = layout_violations(tmp_path)
    expected = (
        "provider mechanism (the GitHub environment file) in the shared tree:"
        " ci/common/wrappers/run-github.sh"
    )
    assert violations == [expected]


def test_a_gh_call_under_the_shared_tree_fails(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    _write(tmp_path / "ci" / "common" / "tools" / "fetch.sh", "gh api repos/x\n")
    violations = layout_violations(tmp_path)
    assert violations == [
        "provider mechanism (the gh CLI) in the shared tree: ci/common/tools/fetch.sh"
    ]


def test_an_emulator_call_under_the_shared_tree_fails(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    _write(tmp_path / "ci" / "common" / "wrappers" / "emulate.sh", "gitlab-ci-local\n")
    violations = layout_violations(tmp_path)
    expected = (
        "provider mechanism (the provider emulator) in the shared tree:"
        " ci/common/wrappers/emulate.sh"
    )
    assert violations == [expected]


def test_a_gitlab_module_left_under_ci_templates_fails(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    _write(tmp_path / "ci" / "templates" / "check.yml")
    violations = layout_violations(tmp_path)
    assert violations == [
        "GitLab module outside ci/gitlab/: ci/templates/check.yml",
        "stray directory under ci/: ci/templates",
    ]


def test_a_missing_home_fails(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    shutil.rmtree(tmp_path / "ci" / "common" / "tools")
    violations = layout_violations(tmp_path)
    assert violations == ["missing home: ci/common/tools/"]


def test_a_missing_github_plumbing_home_fails(tmp_path: Path) -> None:
    _conforming_tree(tmp_path)
    (tmp_path / ".github" / "scripts" / "load-contract.sh").unlink()
    violations = layout_violations(tmp_path)
    assert violations == ["missing home: .github/scripts/load-contract.sh"]


def test_the_committed_tree_conforms_to_the_three_role_layout() -> None:
    """The real-tree assertion (design D6): the committed tree itself must
    conform to the three-role layout — the red state the reorganize
    change's moves then close, slice by slice."""
    violations = layout_violations(REPO_ROOT)
    assert violations == []
