"""The local Python pin and the CI gate image stay on the same minor.

Design D3 pins the local interpreter (mise) and the CI gate-logic image
(`PYTHON_IMAGE` in ci/common/tools/tool-images.env) to the same Python minor, so the gate
code runs on one language version everywhere. This suite proves that
invariant hermetically, from the two pinned files.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _pinned_minor(text: str, pattern: str, source: str) -> str:
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        raise AssertionError(f"{source} does not pin a python <major>.<minor> version")
    return f"{match.group(1)}.{match.group(2)}"


def test_local_python_matches_the_ci_gate_image_minor() -> None:
    mise = (REPO_ROOT / "mise.toml").read_text(encoding="utf-8")
    images = (REPO_ROOT / "ci" / "common" / "tools" / "tool-images.env").read_text(encoding="utf-8")
    local = _pinned_minor(mise, r'^python\s*=\s*"(\d+)\.(\d+)"', "mise.toml")
    ci = _pinned_minor(images, r"^PYTHON_IMAGE=python:(\d+)\.(\d+)", "ci/common/tools/tool-images.env")
    assert local == ci
