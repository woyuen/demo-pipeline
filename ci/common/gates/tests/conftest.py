"""Pytest bootstrap for the gate-logic suite: make ci/common/gates importable (D7).

The tests live inside the `gates` package (gates.tests, the suite's home
beside the modules it tests); pytest's prepend import mode walks the
package's __init__.py chain and puts ci/common on sys.path itself — the
explicit insert below only covers runs that bypass pytest's collection
(e.g. a plain `python3 -m gates.tests.test_x`), and is idempotent.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# The supply-chain test trio's shared sandbox vocabulary (design D4 of the
# degrease change): the digest and registry constants the three files carry
# byte-identical, and the environment base their wrappers run the tools
# with. Per-gate tailored helpers (the stub log's name, the preparation
# inputs, the wrapper harnesses) stay per file.

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
OTHER_DIGEST = "sha256:" + "b" * 64
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"


def supply_chain_env(sandbox: Path, stub_log: Path, **extra: str) -> dict[str, str]:
    """The environment base the trio's wrapper harnesses compose: the
    sandboxed PATH (no host tool can satisfy a missing-tool sample), the
    stub log, and the recorded digest with the per-job registry
    credentials — which never enter an argv."""
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(stub_log),
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
    }
    env.update(extra)
    return env
