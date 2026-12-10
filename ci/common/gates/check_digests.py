"""The digest guard (design D10): every image reference is an immutable
tag@sha256 identity.

Validates both sources of image identity — every entry in the pinned image
file (including the required entries) and every FROM line in the Dockerfile,
resolving ARG pins. The pipeline's own ``image:`` lines are covered by the
repository-owned Semgrep rule through the SAST gate, not here.

Fails closed: a missing file, a missing or malformed entry, or a bare tag is
an error, never a warning, and every error names what is wrong. Paths can be
overridden for testing via CI_TOOL_IMAGES_FILE and DOCKERFILE_PATH.
"""

import os
import re
import sys
from pathlib import Path

from gates.contracts import ContractError, require_image_ref

REQUIRED_IMAGES = (
    "NODE_IMAGE",
    "SEMGREP_IMAGE",
    "KINGFISHER_IMAGE",
    "TRIVY_IMAGE",
    "BUILDAH_IMAGE",
    "ALPINE_IMAGE",
    "PYTHON_IMAGE",
    "CBOMKIT_THEIA_IMAGE",
)

_FROM_LINE = re.compile(r"\s*FROM\s", re.IGNORECASE)
_ARG_LINE = re.compile(r"\s*ARG\s+([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?")


def _check_tool_images(path: Path, errors: list[str]) -> None:
    if not path.is_file():
        errors.append(f"missing pinned image file: {path}")
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    entries = 0
    for line in lines:
        if not line or line.startswith("#"):
            continue
        entries += 1
        key, sep, value = line.partition("=")
        if not sep or not key:
            errors.append(
                f"malformed entry in ci/common/tools/tool-images.env: '{line}'"
                " (expected NAME=tag@sha256:<64 hex>)"
            )
            continue
        try:
            require_image_ref(value, label=f"{key} (ci/common/tools/tool-images.env)")
        except ContractError as error:
            errors.append(str(error))
    if entries == 0:
        errors.append(f"no pinned images in {path}")
    for required in REQUIRED_IMAGES:
        if not any(line.startswith(f"{required}=") for line in lines):
            errors.append(
                f"missing pinned image entry: {required} in ci/common/tools/tool-images.env"
            )


def _check_dockerfile(path: Path, errors: list[str]) -> None:
    if not path.is_file():
        errors.append(f"missing Dockerfile: {path}")
        return
    text = path.read_text(encoding="utf-8")
    from_lines = [line for line in text.splitlines() if _FROM_LINE.match(line)]
    if not from_lines:
        errors.append(f"no FROM line found in {path}")
        return
    arg_defaults: dict[str, str] = {}
    for line in text.splitlines():
        match = _ARG_LINE.match(line)
        if match:
            arg_defaults[match.group(1)] = match.group(2)
    for line in from_lines:
        tokens = line.split()
        ref = next((token for token in tokens[1:] if not token.startswith("--")), "")
        label = f"Dockerfile FROM line: {line}"
        placeholder = _PLACEHOLDER.fullmatch(ref)
        if placeholder:
            var = placeholder.group(1)
            if var not in arg_defaults:
                errors.append(
                    f"unresolvable FROM reference in Dockerfile: '{line}'"
                    f" (no ARG default for {var})"
                )
                continue
            ref = arg_defaults[var]
            label = f"Dockerfile ARG pin {var} (used by '{line}')"
        try:
            require_image_ref(ref, label=label)
        except ContractError as error:
            errors.append(str(error))


def main() -> int:
    """Run the guard; return 0 when every reference is pinned, else 1."""
    repo_root = Path(__file__).resolve().parents[3]
    tool_images = Path(
        os.environ.get("CI_TOOL_IMAGES_FILE") or repo_root / "ci" / "common" / "tools" / "tool-images.env"
    )
    dockerfile = Path(os.environ.get("DOCKERFILE_PATH") or repo_root / "Dockerfile")
    errors: list[str] = []
    _check_tool_images(tool_images, errors)
    _check_dockerfile(dockerfile, errors)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        print(
            "digest check failed: every image reference must be tag@sha256:<64 hex>",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
