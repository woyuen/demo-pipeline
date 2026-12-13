"""The diff-scan baseline resolver (close-audit-findings task 4.1), tested
hermetically with a stub `git` on a sandboxed PATH.

The contract the hooks ride: the platform's
``CI_MERGE_REQUEST_DIFF_BASE_SHA`` passes through verbatim, a resolvable
trunk prints the merge-base, and an unresolvable trunk prints nothing —
the scan-everything direction — with the documented note on stderr and
exit 0. Garbage baselines are rejected downstream by ``require_git_sha``
(test_contracts.py); the mutation checks in this file's history prove the
stub exercises the wrapper's real branches.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

_BASE = "0f1e2d3c4b5a69788796a5b4c3d2e1f00f1e2d3c"

_GIT_STUB = """\
#!/bin/sh
# Stub git: records every invocation; a merge-base invocation prints the
# stubbed base unless GIT_STUB_RC simulates an unresolvable trunk. The
# wrapper invokes `git -C <root> merge-base <trunk> HEAD`, so the subcommand
# is not $1 — scan the arguments for it.
printf '%s\\n' "$*" >>"$GIT_STUB_LOG"
is_merge_base=0
for a in "$@"; do
  [ "$a" = "merge-base" ] && is_merge_base=1
done
if [ "$is_merge_base" -eq 1 ]; then
  if [ "${GIT_STUB_RC:-0}" -ne 0 ]; then
    exit "${GIT_STUB_RC}"
  fi
  printf '%s\\n' "${GIT_STUB_BASE:-}"
  exit 0
fi
exit 0
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "wrappers" / "baseline-commit.sh",
        root / "ci" / "common" / "wrappers" / "baseline-commit.sh",
    )
    git = root / "bin" / "git"
    git.write_text(_GIT_STUB, encoding="utf-8")
    git.chmod(0o755)
    return root


def _run(sandbox: Path, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}/usr/bin:/bin",
        "GIT_STUB_LOG": str(sandbox / "git.log"),
        "GIT_STUB_BASE": _BASE,
    }
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "baseline-commit.sh"), *args],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_platform_diff_base_passes_through_verbatim(sandbox: Path) -> None:
    """On a GitLab MR pipeline the platform's diff base is the baseline:
    verbatim, and `git` is never invoked."""
    log = sandbox / "git.log"
    result = _run(sandbox, CI_MERGE_REQUEST_DIFF_BASE_SHA=_BASE)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{_BASE}\n"
    assert not log.exists()


def test_a_resolvable_trunk_prints_the_merge_base(sandbox: Path) -> None:
    log = sandbox / "git.log"
    result = _run(sandbox)
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{_BASE}\n"
    # The default trunk is origin/main, resolved against HEAD.
    assert "merge-base origin/main HEAD" in log.read_text(encoding="utf-8")


def test_the_trunk_ref_argument_selects_the_trunk(sandbox: Path) -> None:
    log = sandbox / "git.log"
    result = _run(sandbox, "origin/develop")
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{_BASE}\n"
    assert "merge-base origin/develop HEAD" in log.read_text(encoding="utf-8")


def test_an_unresolvable_trunk_scans_everything(sandbox: Path) -> None:
    """The documented direction: no usable trunk ref (a repository without
    a remote yet, a shallow CI checkout) prints nothing on stdout, notes it
    on stderr, and exits 0 — the gates then scan everything instead of
    aborting."""
    result = _run(sandbox, GIT_STUB_RC="1")
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert "no usable trunk ref" in result.stderr
