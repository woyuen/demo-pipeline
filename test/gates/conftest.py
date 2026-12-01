"""Pytest bootstrap for the gate-logic suite: make ci/gates importable (D7)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ci"))
