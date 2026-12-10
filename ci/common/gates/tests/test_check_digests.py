"""The digest guard, ported from spec/check_digests_spec.sh (design D10).

The guard proves that every image reference the build and the scanners rely
on is an immutable tag@sha256 identity. Hermetic: fixtures live in tmp_path,
the real-file paths are overridden through CI_TOOL_IMAGES_FILE and
DOCKERFILE_PATH.
"""

import os
import subprocess
from pathlib import Path

import pytest

from gates import check_digests

DIGEST = "a" * 64


def _valid_tool_images() -> str:
    # SKOPEO_IMAGE is deliberately absent: the promotion tool became a
    # release-pinned binary (regctl), not a digest-pinned image.
    return (
        f"NODE_IMAGE=node:26.13.1-bookworm-slim@sha256:{DIGEST}\n"
        f"SEMGREP_IMAGE=semgrep/semgrep:1.187.0@sha256:{DIGEST}\n"
        f"KINGFISHER_IMAGE=ghcr.io/mongodb/kingfisher:2.6.0@sha256:{DIGEST}\n"
        f"TRIVY_IMAGE=aquasec/trivy:0.76.2@sha256:{DIGEST}\n"
        f"BUILDAH_IMAGE=quay.io/buildah/stable:v1.41.5@sha256:{DIGEST}\n"
        f"ALPINE_IMAGE=alpine:3.24.2@sha256:{DIGEST}\n"
        f"PYTHON_IMAGE=python:3.13-slim@sha256:{DIGEST}\n"
        f"CBOMKIT_THEIA_IMAGE=ghcr.io/cbomkit/cbomkit-theia:1.1.2@sha256:{DIGEST}\n"
    )


def _valid_dockerfile() -> str:
    return (
        f"ARG NODE_BUILD_IMAGE=node:26.13.1@sha256:{DIGEST}\n"
        "FROM ${NODE_BUILD_IMAGE} AS build\n"
        f"FROM gcr.io/distroless/nodejs26:nonroot@sha256:{DIGEST}\n"
    )


@pytest.fixture
def guard_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    images = tmp_path / "tool-images.env"
    dockerfile = tmp_path / "Dockerfile"
    images.write_text(_valid_tool_images(), encoding="utf-8")
    dockerfile.write_text(_valid_dockerfile(), encoding="utf-8")
    monkeypatch.setenv("CI_TOOL_IMAGES_FILE", str(images))
    monkeypatch.setenv("DOCKERFILE_PATH", str(dockerfile))
    return images, dockerfile


def test_guard_passes_when_tool_images_and_dockerfile_are_pinned(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_digests.main() == 0
    assert capsys.readouterr().err == ""


def test_guard_rejects_a_bare_tag_in_the_pinned_image_file(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, dockerfile = guard_files
    images.write_text("NODE_IMAGE=node:26.13.1-bookworm-slim\n", encoding="utf-8")
    dockerfile.write_text(_valid_dockerfile(), encoding="utf-8")
    assert check_digests.main() == 1
    assert "NODE_IMAGE" in capsys.readouterr().err


def test_guard_rejects_a_bare_tag_in_a_dockerfile_from_line(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _images, dockerfile = guard_files
    dockerfile.write_text("FROM node:26.13.1 AS build\n", encoding="utf-8")
    assert check_digests.main() == 1
    assert "Dockerfile" in capsys.readouterr().err


def test_guard_rejects_a_missing_required_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    images.write_text(
        f"SEMGREP_IMAGE=semgrep/semgrep:1.187.0@sha256:{DIGEST}\n", encoding="utf-8"
    )
    assert check_digests.main() == 1
    assert "missing pinned image entry" in capsys.readouterr().err


def test_guard_rejects_a_missing_buildah_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    images.write_text(
        f"NODE_IMAGE=node:26.13.1-bookworm-slim@sha256:{DIGEST}\n"
        f"SEMGREP_IMAGE=semgrep/semgrep:1.187.0@sha256:{DIGEST}\n"
        f"KINGFISHER_IMAGE=ghcr.io/mongodb/kingfisher:2.6.0@sha256:{DIGEST}\n"
        f"TRIVY_IMAGE=aquasec/trivy:0.76.2@sha256:{DIGEST}\n",
        encoding="utf-8",
    )
    assert check_digests.main() == 1
    assert "BUILDAH_IMAGE" in capsys.readouterr().err


def test_guard_rejects_a_bare_tag_buildah_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    with images.open("a", encoding="utf-8") as handle:
        handle.write("BUILDAH_IMAGE=quay.io/buildah/stable:latest\n")
    assert check_digests.main() == 1
    stderr = capsys.readouterr().err
    assert "malformed pinned image for BUILDAH_IMAGE" in stderr


def test_guard_rejects_a_missing_cbomkit_theia_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The CBOMkit-theia image (the image CBOM pass, design D2) is pinned in
    the single source of image identity like every other tool image: a
    pinned file without the entry is refused, naming it."""
    images, _ = guard_files
    kept = [
        line
        for line in _valid_tool_images().splitlines()
        if not line.startswith("CBOMKIT_THEIA_IMAGE=")
    ]
    images.write_text("\n".join(kept) + "\n", encoding="utf-8")
    assert check_digests.main() == 1
    assert "missing pinned image entry: CBOMKIT_THEIA_IMAGE" in capsys.readouterr().err


def test_guard_rejects_a_bare_tag_cbomkit_theia_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The deliberately bad sample: a bare tag entry for the CBOMkit-theia
    image is refused, naming the entry and the tag."""
    images, _ = guard_files
    with images.open("a", encoding="utf-8") as handle:
        handle.write("CBOMKIT_THEIA_IMAGE=ghcr.io/cbomkit/cbomkit-theia:1.1.2\n")
    assert check_digests.main() == 1
    stderr = capsys.readouterr().err
    assert "malformed pinned image for CBOMKIT_THEIA_IMAGE" in stderr
    assert "cbomkit-theia:1.1.2" in stderr


def test_guard_rejects_a_malformed_cbomkit_theia_digest(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    with images.open("a", encoding="utf-8") as handle:
        handle.write(f"CBOMKIT_THEIA_IMAGE=ghcr.io/cbomkit/cbomkit-theia:1.1.2@sha256:{'a' * 63}\n")
    assert check_digests.main() == 1
    assert "malformed pinned image for CBOMKIT_THEIA_IMAGE" in capsys.readouterr().err


def test_guard_rejects_an_unresolvable_arg_in_a_from_line(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _, dockerfile = guard_files
    dockerfile.write_text("FROM ${MISSING_ARG} AS build\n", encoding="utf-8")
    assert check_digests.main() == 1
    assert "unresolvable" in capsys.readouterr().err


def test_guard_requires_no_skopeo_entry(
    guard_files: tuple[Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The promotion tool is no longer an image: the pinned file carries no
    SKOPEO_IMAGE entry and the guard requires none — the promotion runs on
    the pinned Alpine base with regctl installed at job start."""
    assert check_digests.main() == 0
    assert "SKOPEO_IMAGE" not in capsys.readouterr().err


def test_the_pinned_repository_has_no_skopeo_entry() -> None:
    """The single source of image identity carries no SKOPEO_IMAGE entry:
    the promotion's tool is the release-pinned regctl binary, pinned in
    ci/common/tools/tool-versions.list, not a digest-pinned image."""
    lines = (Path(__file__).resolve().parents[4] / "ci" / "common" / "tools" / "tool-images.env").read_text(
        encoding="utf-8"
    ).splitlines()
    entries = [line for line in lines if line.startswith("SKOPEO_IMAGE=")]
    assert entries == [], entries


def test_guard_rejects_a_missing_alpine_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    kept = [
        line
        for line in _valid_tool_images().splitlines()
        if not line.startswith("ALPINE_IMAGE=")
    ]
    images.write_text("\n".join(kept) + "\n", encoding="utf-8")
    assert check_digests.main() == 1
    assert "missing pinned image entry: ALPINE_IMAGE" in capsys.readouterr().err


def test_guard_rejects_a_bare_tag_alpine_entry(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    with images.open("a", encoding="utf-8") as handle:
        handle.write("ALPINE_IMAGE=alpine:latest\n")
    assert check_digests.main() == 1
    stderr = capsys.readouterr().err
    assert "malformed pinned image for ALPINE_IMAGE" in stderr
    assert "alpine:latest" in stderr


def test_guard_rejects_a_malformed_alpine_digest(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    with images.open("a", encoding="utf-8") as handle:
        handle.write(f"ALPINE_IMAGE=alpine:3.24.2@sha256:{'a' * 63}\n")
    assert check_digests.main() == 1
    assert "malformed pinned image for ALPINE_IMAGE" in capsys.readouterr().err


def test_guard_fails_closed_on_a_missing_pinned_image_file(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    images, _ = guard_files
    images.unlink()
    assert check_digests.main() == 1
    assert "missing pinned image file" in capsys.readouterr().err


def test_guard_fails_closed_on_a_missing_dockerfile(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _, dockerfile = guard_files
    dockerfile.unlink()
    assert check_digests.main() == 1
    assert "missing Dockerfile" in capsys.readouterr().err


def test_guard_fails_closed_when_the_dockerfile_has_no_from_line(
    guard_files: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    _, dockerfile = guard_files
    dockerfile.write_text("RUN true\n", encoding="utf-8")
    assert check_digests.main() == 1
    assert "no FROM line found" in capsys.readouterr().err


def test_guard_module_invocation_passes_on_the_pinned_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The CI job's exact invocation: the adapter sets the import path inline
    # and calls the gate module; the guard resolves the repository root from
    # its own file location, so the working directory does not matter.
    monkeypatch.delenv("CI_TOOL_IMAGES_FILE", raising=False)
    monkeypatch.delenv("DOCKERFILE_PATH", raising=False)
    repo_root = Path(__file__).resolve().parents[4]
    result = subprocess.run(
        ["python3", "-m", "gates.check_digests"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(repo_root / "ci" / "common")},
        check=False,
    )
    assert result.returncode == 0, result.stderr
