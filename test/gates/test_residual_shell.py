"""The residual shell: installers and database prefetches, tested from
pytest via subprocess with stubbed tools on PATH (design D5, D8).

Ported from spec/install_tools_spec.sh, spec/vuln_db_spec.sh and
spec/grype_db_spec.sh, hermetically: wget, date, trivy and grype are stubs;
the checksums are computed from the fixture artifacts, so a mismatch is
provable by tampering with the fixture.
"""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]

_NOW = 1_700_000_000
_MAX_AGE = 64_800  # 18 hours, in seconds — the window both prefetches enforce

_WGET_STUB = """\
#!/bin/sh
# Stub download: serves the file whose basename matches the URL from
# $WGET_FIXTURE; a missing file or WGET_RC != 0 simulates a failed download.
# Every completed fetch is logged to $WGET_LOG (its basename), so a test can
# count exactly what was fetched.
out=
url=
prev=
for a in "$@"; do
  case $prev in
    -O) out=$a ;;
  esac
  case $a in
    http*) url=$a ;;
  esac
  prev=$a
done
[ "${WGET_RC:-0}" -ne 0 ] && exit "$WGET_RC"
if [ -n "${WGET_OMIT:-}" ] && [ "$(basename "$url")" = "$WGET_OMIT" ]; then
  exit 1
fi
if [ -n "${WGET_LOG:-}" ]; then
  printf '%s\\n' "$(basename "$url")" >>"$WGET_LOG"
fi
src="$WGET_FIXTURE/$(basename "$url")"
if [ ! -f "$src" ]; then
  echo "wget stub: no fixture for $url" >&2
  exit 1
fi
cp "$src" "$out"
"""

_DATE_STUB = """\
#!/bin/sh
# Fake clock: the tests pin "now" through FAKE_NOW (epoch seconds).
printf '%s\\n' "$FAKE_NOW"
"""


def _versions() -> dict[str, str]:
    versions = {}
    for line in (REPO_ROOT / "ci" / "tool-versions.list").read_text(
        encoding="utf-8"
    ).splitlines():
        name, _, value = line.partition("=")
        if name.endswith("_VERSION"):
            versions[name] = value
    return versions


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "lib.sh", root / "ci" / "lib.sh")
    for installer in ("syft", "grype", "cosign"):
        shutil.copy2(
            REPO_ROOT / "ci" / f"install-{installer}.sh",
            root / "ci" / f"install-{installer}.sh",
        )
    shutil.copy2(REPO_ROOT / "ci" / "tool-versions.list", root / "ci" / "tool-versions.list")
    shutil.copy2(REPO_ROOT / "ci" / "grype-db.sh", root / "ci" / "grype-db.sh")
    wget = root / "bin" / "wget"
    wget.write_text(_WGET_STUB, encoding="utf-8")
    wget.chmod(0o755)
    date = root / "bin" / "date"
    date.write_text(_DATE_STUB, encoding="utf-8")
    date.chmod(0o755)
    return root


def _base_env(sandbox: Path) -> dict[str, str]:
    return {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}/usr/bin:/bin",
        "FAKE_NOW": str(_NOW),
    }


def _make_release(root: Path, tool: str, version: str) -> Path:
    """A fixture release directory: artifact, checksums, computed honestly."""
    release = root / "release"
    release.mkdir(exist_ok=True)
    binary = release / tool
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    if tool == "cosign":
        asset = release / "cosign-linux-amd64"
        shutil.copy2(binary, asset)
        checksums = release / "cosign_checksums.txt"
        checksums.write_text(f"{_sha256(asset)}  {asset.name}\n", encoding="utf-8")
        return release
    asset_name = f"{tool}_{version}_linux_amd64.tar.gz"
    subprocess.run(
        ["tar", "-C", str(release), "-czf", str(release / asset_name), tool],
        check=True,
    )
    asset = release / asset_name
    checksums = release / f"{tool}_{version}_checksums.txt"
    checksums.write_text(f"{_sha256(asset)}  {asset_name}\n", encoding="utf-8")
    return release


def _run_install(sandbox: Path, tool: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _base_env(sandbox)
    env.update(
        {
            "WGET_FIXTURE": str(sandbox / "release"),
            "INSTALL_DIR": str(sandbox / "usr-local"),
        }
    )
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / f"install-{tool}.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def release(sandbox: Path) -> Path:
    versions = _versions()
    for tool in ("syft", "grype", "cosign"):
        _make_release(sandbox, tool, versions[f"{tool.upper()}_VERSION"])
    return sandbox / "release"


@pytest.mark.parametrize("tool", ["syft", "grype", "cosign"])
def test_installer_installs_from_the_checksum_verified_release(
    sandbox: Path, release: Path, tool: str
) -> None:
    versions = _versions()
    result = _run_install(sandbox, tool)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "usr-local" / tool).is_file()
    version = versions[f"{tool.upper()}_VERSION"]
    assert f"{tool} {version} installed" in result.stdout + result.stderr


def test_installer_fails_closed_on_a_checksum_mismatch_and_installs_nothing(
    sandbox: Path, release: Path
) -> None:
    versions = _versions()
    version = versions["SYFT_VERSION"]
    asset = f"syft_{version}_linux_amd64.tar.gz"
    (release / f"syft_{version}_checksums.txt").write_text(
        f"{'0' * 64}  {asset}\n", encoding="utf-8"
    )
    result = _run_install(sandbox, "syft")
    assert result.returncode != 0
    assert "does not match the release checksums file" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "syft").exists()


def test_installer_fails_closed_when_the_version_entry_is_missing(
    sandbox: Path, release: Path
) -> None:
    versions_file = sandbox / "ci" / "tool-versions.list"
    kept = [
        line
        for line in versions_file.read_text(encoding="utf-8").splitlines()
        if not line.startswith("SYFT_VERSION=")
    ]
    versions_file.write_text("\n".join(kept) + "\n", encoding="utf-8")
    result = _run_install(sandbox, "syft")
    assert result.returncode != 0
    assert "missing tool version: SYFT_VERSION" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "syft").exists()


def test_installer_fails_closed_when_the_version_entry_is_malformed(
    sandbox: Path, release: Path
) -> None:
    versions_file = sandbox / "ci" / "tool-versions.list"
    with versions_file.open("a", encoding="utf-8") as handle:
        handle.write("SYFT_VERSION=v1.57.2\n")
    result = _run_install(sandbox, "syft")
    assert result.returncode != 0
    assert "malformed tool version for SYFT_VERSION" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "syft").exists()


def test_installer_fails_closed_when_the_artifact_download_fails(
    sandbox: Path, release: Path
) -> None:
    versions = _versions()
    result = _run_install(sandbox, "syft", WGET_RC="1")
    asset = f"syft_{versions['SYFT_VERSION']}_linux_amd64.tar.gz"
    assert result.returncode != 0
    assert f"downloading {asset} failed" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "syft").exists()


def test_installer_fails_closed_when_the_checksums_file_cannot_be_downloaded(
    sandbox: Path, release: Path
) -> None:
    versions = _versions()
    result = _run_install(
        sandbox, "syft", WGET_OMIT=f"syft_{versions['SYFT_VERSION']}_checksums.txt"
    )
    assert result.returncode != 0
    assert (
        f"downloading syft_{versions['SYFT_VERSION']}_checksums.txt failed"
        in result.stdout + result.stderr
    )
    assert not (sandbox / "usr-local" / "syft").exists()


def _asset_name(tool: str, version: str) -> str:
    if tool == "cosign":
        return "cosign-linux-amd64"
    return f"{tool}_{version}_linux_amd64.tar.gz"


def _checksums_name(tool: str, version: str) -> str:
    if tool == "cosign":
        return "cosign_checksums.txt"
    return f"{tool}_{version}_checksums.txt"


def test_installer_takes_a_cached_tarball_and_fetches_the_checksums_fresh(
    sandbox: Path, release: Path
) -> None:
    """Design D3: a cached release tarball is used as-is — the tarball URL is
    not fetched — while the release's published checksums file is fetched
    fresh on every run and the cached bytes are verified against it."""
    versions = _versions()
    for tool in ("syft", "grype", "cosign"):
        version = versions[f"{tool.upper()}_VERSION"]
        cache = sandbox / "tarball-cache"
        cache.mkdir(exist_ok=True)
        shutil.copy2(
            release / _asset_name(tool, version), cache / _asset_name(tool, version)
        )
        log = sandbox / f"wget-{tool}.log"
        result = _run_install(
            sandbox, tool, TARBALL_CACHE_DIR=str(cache), WGET_LOG=str(log)
        )
        assert result.returncode == 0, result.stderr
        assert (sandbox / "usr-local" / tool).is_file()
        fetched = log.read_text(encoding="utf-8").splitlines()
        assert fetched == [_checksums_name(tool, version)], fetched


def test_installer_downloads_the_tarball_only_on_a_cache_miss(
    sandbox: Path, release: Path
) -> None:
    versions = _versions()
    for tool in ("syft", "grype", "cosign"):
        version = versions[f"{tool.upper()}_VERSION"]
        # The cache directory does not exist yet: the helper must create it
        # before storing, or the first run of a fresh workspace caches
        # nothing (the "no matching files" warning the trial showed).
        cache = sandbox / "tarball-cache"
        log = sandbox / f"wget-{tool}.log"
        result = _run_install(
            sandbox, tool, TARBALL_CACHE_DIR=str(cache), WGET_LOG=str(log)
        )
        assert result.returncode == 0, result.stderr
        fetched = log.read_text(encoding="utf-8").splitlines()
        asset = _asset_name(tool, version)
        assert fetched == [asset, _checksums_name(tool, version)], fetched
        # The fetched tarball lands in the (newly created) cache for the
        # next run.
        assert (cache / asset).is_file()


def test_installer_fails_closed_on_a_tampered_cached_tarball(
    sandbox: Path, release: Path
) -> None:
    """The bad sample: a tampered cached tarball does not match the freshly
    fetched checksums file — the installer exits non-zero naming the tool
    and installs nothing."""
    versions = _versions()
    for tool in ("syft", "grype", "cosign"):
        version = versions[f"{tool.upper()}_VERSION"]
        cache = sandbox / "tarball-cache"
        cache.mkdir(exist_ok=True)
        asset = _asset_name(tool, version)
        shutil.copy2(release / asset, cache / asset)
        with (cache / asset).open("ab") as handle:
            handle.write(b"tampered")
        result = _run_install(sandbox, tool, TARBALL_CACHE_DIR=str(cache))
        assert result.returncode != 0
        assert "does not match the release checksums file" in result.stdout + result.stderr
        assert f"install-{tool}" in result.stdout + result.stderr
        assert not (sandbox / "usr-local" / tool).exists()


def test_installer_fails_closed_when_the_checksums_fetch_fails_with_a_cache_hit(
    sandbox: Path, release: Path
) -> None:
    """The checksums file is never cached: with the tarball in the cache but
    the fresh checksums fetch failing, nothing is installed."""
    versions = _versions()
    tool = "syft"
    version = versions["SYFT_VERSION"]
    cache = sandbox / "tarball-cache"
    cache.mkdir(exist_ok=True)
    asset = _asset_name(tool, version)
    shutil.copy2(release / asset, cache / asset)
    result = _run_install(
        sandbox, tool, TARBALL_CACHE_DIR=str(cache), WGET_OMIT=f"syft_{version}_checksums.txt"
    )
    assert result.returncode != 0
    assert (
        f"downloading syft_{version}_checksums.txt failed" in result.stdout + result.stderr
    )
    assert not (sandbox / "usr-local" / tool).exists()


# --- database prefetches -----------------------------------------------------


def _prefetch_env(sandbox: Path, cache: Path, stub_log: str, **extra: str) -> dict[str, str]:
    env = _base_env(sandbox)
    env.update({"STUB_LOG": stub_log})
    env.update(extra)
    return env


def _run_prefetch(
    sandbox: Path,
    script: str,
    cache: Path,
    stub_log: Path,
    stub_rc: int = 0,
    **env_extra: str,
) -> subprocess.CompletedProcess[str]:
    env = _base_env(sandbox)
    env.update({"FAKE_NOW": str(_NOW)})
    env["GRYPE_DB_CACHE_DIR"] = str(cache)
    env["GRYPE_STUB_LOG"] = str(stub_log)
    env["GRYPE_STUB_RC"] = str(stub_rc)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / f"{script}.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def prefetch_sandbox(sandbox: Path) -> tuple[Path, Path]:
    grype = sandbox / "bin" / "grype"
    grype.write_text(
        '#!/bin/sh\nprintf \'%s\\n\' "$*" >>"$GRYPE_STUB_LOG"\n'
        'exit "${GRYPE_STUB_RC:-0}"\n',
        encoding="utf-8",
    )
    grype.chmod(0o755)
    cache = sandbox / "cache"
    cache.mkdir()
    return sandbox, cache


def test_prefetch_downloads_when_the_cache_holds_no_stamp(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    assert log.is_file()
    stamp = cache / ".grype-db-fetched"
    assert stamp.read_text(encoding="utf-8").strip() == str(_NOW)


def test_prefetch_reuses_a_fresh_stamp_and_downloads_nothing(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    stamp = cache / ".grype-db-fetched"
    fresh = _NOW - _MAX_AGE + 1
    stamp.write_text(f"{fresh}\n", encoding="utf-8")
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    assert not log.exists()
    assert stamp.read_text(encoding="utf-8").strip() == str(fresh)


def test_prefetch_downloads_again_when_the_stamp_is_stale(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    stamp = cache / ".grype-db-fetched"
    stamp.write_text(f"{_NOW - _MAX_AGE - 1}\n", encoding="utf-8")
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    assert log.is_file()
    assert stamp.read_text(encoding="utf-8").strip() == str(_NOW)


def test_prefetch_fails_and_leaves_no_stamp_when_the_download_fails(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log, stub_rc=1)
    assert result.returncode != 0
    assert not (cache / ".grype-db-fetched").exists()


def test_grype_prefetch_applies_no_severity_threshold_of_its_own(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    argv = log.read_text(encoding="utf-8")
    assert "--fail-on" not in argv
    assert "severity" not in argv
