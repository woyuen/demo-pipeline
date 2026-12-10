"""Every gate module runs as a script with all helpers already defined.

Regression guard (observed in CI with gates.semgrep_rules): a module's
``if __name__ == "__main__":`` entry placed above helpers it calls at run
time crashes with a NameError — invisible to every in-process test, which
imports the module whole and never executes the entry block. The rule: the
script entry block must be the module's FINAL top-level statement, so every
import, constant, class, and function is defined by the time main() runs.
An import-time bootstrap (sys.path fixups, computed constants) stays free
to live anywhere above it.
"""

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

_MODULES = sorted((REPO_ROOT / "ci" / "common" / "gates").glob("*.py"))


def _is_script_entry(node: ast.stmt) -> bool:
    """A top-level ``if __name__ == "__main__":`` block."""
    if not isinstance(node, ast.If):
        return False
    test = node.test
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name)
        and test.left.id == "__name__"
        and len(test.ops) == 1
        and isinstance(test.ops[0], ast.Eq)
        and len(test.comparators) == 1
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value == "__main__"
    )


@pytest.mark.parametrize("path", _MODULES, ids=lambda p: p.name)
def test_the_script_entry_is_the_final_statement(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    entries = [node for node in tree.body if _is_script_entry(node)]
    assert len(entries) <= 1, (
        f"{path.name}: more than one __main__ entry block — one invocation"
        " contract per module"
    )
    if not entries:
        return
    assert tree.body[-1] is entries[0], (
        f"{path.name}: the __main__ entry block is not the module's last"
        f" top-level statement ({ast.unparse(tree.body[-1])[:48]} follows"
        " it); a module run as a script (python3 -m gates.<module>)"
        " executes its top level in order and stops at the entry block, so"
        " anything defined below it is missing when main() runs — the"
        " NameError class observed in CI"
    )
