"""The residual shell: installers and database prefetches, tested from
pytest via subprocess with stubbed tools on PATH (design D5, D8).

Ported from spec/install_tools_spec.sh, spec/vuln_db_spec.sh and
spec/grype_db_spec.sh, hermetically: wget, date, trivy and grype are stubs;
the committed digests point at the fixture release assets, so a mismatch is
provable by tampering with the fixture.
"""

import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

_NOW = 1_700_000_000
_MAX_AGE = 86_400  # 24 hours, in seconds — the window both prefetches enforce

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

_APK_STUB = """\
#!/bin/sh
# Stub package manager: records every invocation and returns a controlled
# verdict, so the runtime-library preinstall is provable without a network.
: "${APK_STUB_LOG:?APK_STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$APK_STUB_LOG"
exit "${APK_STUB_RC:-0}"
"""


def _versions() -> dict[str, str]:
    versions = {}
    for line in (REPO_ROOT / "ci" / "common" / "tools" / "tool-versions.list").read_text(
        encoding="utf-8"
    ).splitlines():
        name, _, value = line.partition("=")
        if name.endswith("_VERSION"):
            versions[name] = value
    return versions


# The version entry each installer reads in ci/common/tools/tool-versions.list: cbom is
# cdxgen's CBOM alias, so its entry carries the tool's full name
# (CDXGEN_CBOM_VERSION), not CBOM_VERSION.
_VERSION_VARS = {
    "syft": "SYFT_VERSION",
    "grype": "GRYPE_VERSION",
    "cosign": "COSIGN_VERSION",
    "cbom": "CDXGEN_CBOM_VERSION",
}


def _version_var(tool: str) -> str:
    return _VERSION_VARS[tool]


# The committed-digest entry each installer reads in
# ci/common/tools/tool-versions.list (the audit's fix): cbom is cdxgen's
# CBOM alias, so its entry carries the tool's full name
# (CDXGEN_CBOM_SHA256), not CBOM_SHA256.
_DIGEST_VARS = {
    "syft": "SYFT_SHA256",
    "grype": "GRYPE_SHA256",
    "cosign": "COSIGN_SHA256",
    "cbom": "CDXGEN_CBOM_SHA256",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "tools").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "common" / "tools" / "lib.sh", root / "ci" / "common" / "tools" / "lib.sh")
    for installer in ("syft", "grype", "cosign", "cbom", "cyclonedx-cli"):
        shutil.copy2(
            REPO_ROOT / "ci" / "common" / "tools" / f"install-{installer}.sh",
            root / "ci" / "common" / "tools" / f"install-{installer}.sh",
        )
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "tools" / "tool-versions.list",
        root / "ci" / "common" / "tools" / "tool-versions.list",
    )
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "grype-db.sh", root / "ci" / "common" / "wrappers" / "grype-db.sh")
    wget = root / "bin" / "wget"
    wget.write_text(_WGET_STUB, encoding="utf-8")
    wget.chmod(0o755)
    date = root / "bin" / "date"
    date.write_text(_DATE_STUB, encoding="utf-8")
    date.chmod(0o755)
    apk = root / "bin" / "apk"
    apk.write_text(_APK_STUB, encoding="utf-8")
    apk.chmod(0o755)
    # The fixture libraries the runtime-library staging searches: the C++
    # runtime and ICU, the shared libraries the caxa-packaged cdxgen alias
    # and the cyclonedx-cli musl binary dynamically link.
    lib = root / "lib"
    lib.mkdir()
    for name in ("libstdc++.so.6", "libgcc_s.so.1", "libicuuc.so.76"):
        (lib / name).write_text("lib\n", encoding="utf-8")
    # The fixture ICU data file (the icu-data-en package's .dat under its
    # versioned tree): the ICU-data staging searches the sandbox (the seam
    # the installer honors), like the library staging searches RUNTIME_LIB_DIRS.
    data = root / "share-icu" / "78.1"
    data.mkdir(parents=True)
    (data / "icudt78l.dat").write_text("icu-data\n", encoding="utf-8")
    return root


def _base_env(sandbox: Path) -> dict[str, str]:
    return {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}/usr/bin:/bin",
        "FAKE_NOW": str(_NOW),
        "APK_STUB_LOG": str(sandbox / "apk.log"),
        # The runtime-library staging (design D1 of harden-pipeline-
        # isolation) searches the base's library paths; the sandbox stages
        # fixture libraries there instead (the seam the helper honors).
        "RUNTIME_LIB_DIRS": str(sandbox / "lib"),
        # The ICU-data staging's search path, the same seam pattern.
        "ICU_DATA_SRC": str(sandbox / "share-icu"),
    }


def _make_release(root: Path, tool: str, version: str) -> Path:
    """A fixture release directory: the asset alone — no published checksums
    file is shipped or fetched, the verification pin is the committed
    digest (the audit's fix)."""
    release = root / "release"
    release.mkdir(exist_ok=True)
    binary = release / tool
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    if tool == "cosign":
        asset = release / "cosign-linux-amd64"
        shutil.copy2(binary, asset)
        return release
    if tool == "cbom":
        # cdxgen's release ships the CBOM alias as a standalone (musl)
        # binary beside a `.sha256` sidecar in sha256sum format — no
        # tarball, no aggregated checksums file. The fixture ships the
        # binary alone: the sidecar was the out-of-band resolution source,
        # not a runtime fetch.
        asset = release / "cbom-linux-amd64-musl"
        shutil.copy2(binary, asset)
        return release
    asset_name = f"{tool}_{version}_linux_amd64.tar.gz"
    subprocess.run(
        ["tar", "-C", str(release), "-czf", str(release / asset_name), tool],
        check=True,
    )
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
        [str(sandbox / "ci" / "common" / "tools" / f"install-{tool}.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def release(sandbox: Path) -> Path:
    versions = _versions()
    for tool in ("syft", "grype", "cosign", "cbom"):
        _make_release(sandbox, tool, versions[_version_var(tool)])
    # The committed-digest entries point at the fixture release's honest
    # asset bytes, so every verification is provable by tampering with the
    # fixture (the repository's real entries stay out of the tests).
    for tool in ("syft", "grype", "cosign", "cbom"):
        asset = sandbox / "release" / _asset_name(tool, versions[_version_var(tool)])
        _set_entry(sandbox, f"{_DIGEST_VARS[tool]}=sha256:{_sha256(asset)}")
    return sandbox / "release"


@pytest.mark.parametrize("tool", ["syft", "grype", "cosign", "cbom"])
def test_installer_installs_from_the_committed_digest_release(
    sandbox: Path, release: Path, tool: str
) -> None:
    """The committed-digest pattern: the download is verified in-repo
    against the committed digest — no checksums file is fetched at runtime
    (the wget log holds the asset only)."""
    versions = _versions()
    log = sandbox / f"wget-{tool}.log"
    result = _run_install(sandbox, tool, WGET_LOG=str(log))
    assert result.returncode == 0, result.stderr
    assert (sandbox / "usr-local" / tool).is_file()
    version = versions[_version_var(tool)]
    assert f"{tool} {version} installed" in result.stdout + result.stderr
    assert log.read_text(encoding="utf-8").splitlines() == [
        _asset_name(tool, version)
    ]


def test_installer_fails_closed_when_the_version_entry_is_missing(
    sandbox: Path, release: Path
) -> None:
    versions_file = sandbox / "ci" / "common" / "tools" / "tool-versions.list"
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
    versions_file = sandbox / "ci" / "common" / "tools" / "tool-versions.list"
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


def _asset_name(tool: str, version: str) -> str:
    if tool == "cosign":
        return "cosign-linux-amd64"
    if tool == "cbom":
        return "cbom-linux-amd64-musl"
    return f"{tool}_{version}_linux_amd64.tar.gz"


# --- committed digests for the release-asset tools -----------------------------
# The audit finding (close-audit-findings): the four release-asset tools'
# integrity pin is the committed sha256 digest in
# ci/common/tools/tool-versions.list, verified in-repo — a release's
# published checksums travel over the same channel as the asset and prove
# nothing about a compromised origin, so the installers never fetch one.


@pytest.mark.parametrize("tool", ["grype", "syft", "cosign", "cbom"])
def test_installer_fails_closed_when_the_asset_does_not_match_the_committed_digest(
    sandbox: Path, release: Path, tool: str
) -> None:
    """The bad sample: the downloaded bytes do not match the committed
    digest — the installer exits non-zero naming the mismatch (and the
    tool) and installs nothing, whatever the release's own checksums file
    would say about them."""
    versions = _versions()
    asset = release / _asset_name(tool, versions[_version_var(tool)])
    with asset.open("ab") as handle:
        handle.write(b"tampered")
    result = _run_install(sandbox, tool)
    assert result.returncode != 0
    assert "does not match the committed digest" in result.stdout + result.stderr
    assert f"install-{tool}" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / tool).exists()


@pytest.mark.parametrize("tool", ["grype", "syft", "cosign", "cbom"])
def test_installer_fails_closed_when_the_committed_digest_entry_is_missing(
    sandbox: Path, release: Path, tool: str
) -> None:
    """A missing pin must fail closed, never downgrade to the publisher's
    checksums file: the installer exits non-zero naming the missing entry."""
    versions_file = sandbox / "ci" / "common" / "tools" / "tool-versions.list"
    var = _DIGEST_VARS[tool]
    kept = [
        line
        for line in versions_file.read_text(encoding="utf-8").splitlines()
        if not line.startswith(f"{var}=")
    ]
    versions_file.write_text("\n".join(kept) + "\n", encoding="utf-8")
    result = _run_install(sandbox, tool)
    assert result.returncode != 0
    assert f"missing tool digest: {var}" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / tool).exists()


def test_installer_takes_a_cached_tarball_and_verifies_it(
    sandbox: Path, release: Path
) -> None:
    """A cached release asset is still verified against the committed
    digest: nothing is fetched at all (no checksums file exists to fetch),
    the cached bytes are verified, and the install proceeds."""
    versions = _versions()
    for tool in ("syft", "grype", "cosign", "cbom"):
        version = versions[_version_var(tool)]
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
        assert not log.exists()


def test_installer_downloads_the_tarball_only_on_a_cache_miss(
    sandbox: Path, release: Path
) -> None:
    versions = _versions()
    for tool in ("syft", "grype", "cosign", "cbom"):
        version = versions[_version_var(tool)]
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
        assert fetched == [asset], fetched
        # The fetched tarball lands in the (newly created) cache for the
        # next run.
        assert (cache / asset).is_file()


def test_installer_fails_closed_on_a_tampered_cached_tarball(
    sandbox: Path, release: Path
) -> None:
    """The bad sample: a tampered cached tarball does not match the
    committed digest — the installer exits non-zero naming the tool
    and installs nothing."""
    versions = _versions()
    for tool in ("syft", "grype", "cosign", "cbom"):
        version = versions[_version_var(tool)]
        cache = sandbox / "tarball-cache"
        cache.mkdir(exist_ok=True)
        asset = _asset_name(tool, version)
        shutil.copy2(release / asset, cache / asset)
        with (cache / asset).open("ab") as handle:
            handle.write(b"tampered")
        result = _run_install(sandbox, tool, TARBALL_CACHE_DIR=str(cache))
        assert result.returncode != 0
        assert "does not match the committed digest" in result.stdout + result.stderr
        assert f"install-{tool}" in result.stdout + result.stderr
        assert not (sandbox / "usr-local" / tool).exists()


def test_cbom_installer_preinstalls_the_cxx_runtime(
    sandbox: Path, release: Path
) -> None:
    """Measured on the first real run (2026-12-02): the caxa-packaged
    cdxgen binary embeds a Node runtime that dynamically links the C++
    runtime shared libraries, which the pinned Alpine base does not ship —
    the binary failed to load with `libstdc++.so.6: No such file or
    directory`. The installer preinstalls them at job start, before the
    binary is ever executed."""
    result = _run_install(sandbox, "cbom")
    assert result.returncode == 0, result.stderr
    log = (sandbox / "apk.log").read_text(encoding="utf-8")
    assert "add --no-cache libstdc++ libgcc" in log, log


def test_cbom_installer_stages_the_runtime_libraries_beside_the_binary(
    sandbox: Path, release: Path
) -> None:
    """The isolated scan invocations (design D1 of harden-pipeline-
    isolation) run the binary in a fresh container whose /usr/local/bin is
    the mounted bin directory: the installer stages the runtime libraries
    beside the binary, so they travel with it (LD_LIBRARY_PATH)."""
    result = _run_install(sandbox, "cbom")
    assert result.returncode == 0, result.stderr
    staged = {p.name for p in (sandbox / "usr-local").iterdir()}
    assert {"libstdc++.so.6", "libgcc_s.so.1"} <= staged, staged


def test_cbom_installer_fails_closed_when_no_runtime_library_matches(
    sandbox: Path, release: Path
) -> None:
    """The bad sample: the staging searches the configured library paths
    and finds nothing — the binary cannot run without the libraries, so
    the installer fails closed and installs nothing."""
    sandbox_run = _run_install(
        sandbox, "cbom", RUNTIME_LIB_DIRS=str(sandbox / "empty")
    )
    assert sandbox_run.returncode != 0
    assert "no runtime library matched" in sandbox_run.stdout + sandbox_run.stderr
    assert not (sandbox / "usr-local" / "cbom").exists()


def test_cbom_installer_fails_closed_when_the_runtime_preinstall_fails(
    sandbox: Path, release: Path
) -> None:
    """A failed preinstall is a failed install: without the C++ runtime the
    binary cannot run, so nothing is installed and the job fails."""
    result = _run_install(sandbox, "cbom", APK_STUB_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "usr-local" / "cbom").exists()


def test_cbom_installer_installs_where_no_package_manager_exists(
    sandbox: Path, release: Path
) -> None:
    """Without apk on PATH (no package repository to install from) the
    preinstall step is a no-op: the checksum-verified binary still installs.
    (A host that is not Alpine must carry the runtime libraries another
    way — the Alpine job base is where the installer is contractually
    run.)"""
    (sandbox / "bin" / "apk").unlink()
    log = sandbox / "apk.log"
    result = _run_install(sandbox, "cbom", APK_STUB_LOG=str(log))
    assert result.returncode == 0, result.stderr
    assert (sandbox / "usr-local" / "cbom").is_file()
    assert not log.exists()


# --- committed-digest installer (cyclonedx-cli) -------------------------------
# cyclonedx-cli publishes no checksums sidecar: its integrity pin is the
# committed digest in ci/common/tools/tool-versions.list (design D2) — verified in-repo,
# never fetched at runtime. The tests override the digest entry with the
# fixture asset's honest sha256, so the verification is provable by
# tampering with the fixture.


def _set_entry(sandbox: Path, entry: str) -> None:
    """Replace or append one entry in the sandbox's tool-versions.list."""
    versions_file = sandbox / "ci" / "common" / "tools" / "tool-versions.list"
    kept = [
        line
        for line in versions_file.read_text(encoding="utf-8").splitlines()
        if not line.startswith(f"{entry.partition('=')[0]}=")
    ]
    kept.append(entry)
    versions_file.write_text("\n".join(kept) + "\n", encoding="utf-8")


@pytest.fixture
def cli_release(sandbox: Path) -> Path:
    """A fixture cyclonedx-cli release: the standalone musl binary, hashed
    honestly, with the committed digest entry pointing at it."""
    release = sandbox / "release"
    release.mkdir(exist_ok=True)
    asset = release / "cyclonedx-linux-musl-x64"
    asset.write_text("#!/bin/sh\necho cyclonedx\n", encoding="utf-8")
    _set_entry(sandbox, f"CYCLONEDX_CLI_SHA256=sha256:{_sha256(asset)}")
    return release


def test_committed_digest_installer_installs_from_the_pinned_release(
    sandbox: Path, cli_release: Path
) -> None:
    """The committed-digest pattern: the download is verified against the
    committed digest — no sidecar is fetched at runtime (the wget log holds
    the asset only) — and the standalone binary is installed under its
    stable command name."""
    log = sandbox / "wget-cli.log"
    result = _run_install(sandbox, "cyclonedx-cli", WGET_LOG=str(log))
    assert result.returncode == 0, result.stderr
    assert (sandbox / "usr-local" / "cyclonedx").is_file()
    assert (sandbox / "usr-local" / "cyclonedx-cli").exists() is False
    version = _versions()["CYCLONEDX_CLI_VERSION"]
    assert f"cyclonedx {version} installed" in result.stdout + result.stderr
    assert log.read_text(encoding="utf-8").splitlines() == [
        "cyclonedx-linux-musl-x64"
    ]


def test_committed_digest_installer_fails_closed_on_a_tampered_download(
    sandbox: Path, cli_release: Path
) -> None:
    """The bad sample: the download does not match the committed digest —
    the installer exits non-zero naming the mismatch and installs nothing."""
    asset = cli_release / "cyclonedx-linux-musl-x64"
    asset.write_text("#!/bin/sh\necho tampered\n", encoding="utf-8")
    result = _run_install(sandbox, "cyclonedx-cli")
    assert result.returncode != 0
    assert "does not match the committed digest" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "cyclonedx").exists()


def test_committed_digest_installer_fails_closed_when_the_version_entry_is_missing(
    sandbox: Path, cli_release: Path
) -> None:
    versions_file = sandbox / "ci" / "common" / "tools" / "tool-versions.list"
    kept = [
        line
        for line in versions_file.read_text(encoding="utf-8").splitlines()
        if not line.startswith("CYCLONEDX_CLI_VERSION=")
    ]
    versions_file.write_text("\n".join(kept) + "\n", encoding="utf-8")
    result = _run_install(sandbox, "cyclonedx-cli")
    assert result.returncode != 0
    assert "missing tool version: CYCLONEDX_CLI_VERSION" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "cyclonedx").exists()


@pytest.mark.parametrize(
    "digest", ["", "0095dcfe", "sha256:short", "sha256:" + "A" * 64, "not-a-digest"]
)
def test_committed_digest_installer_fails_closed_on_a_malformed_digest_entry(
    sandbox: Path, cli_release: Path, digest: str
) -> None:
    _set_entry(sandbox, f"CYCLONEDX_CLI_SHA256={digest}")
    result = _run_install(sandbox, "cyclonedx-cli")
    assert result.returncode != 0
    assert "CYCLONEDX_CLI_SHA256" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "cyclonedx").exists()


def test_committed_digest_installer_takes_a_cached_binary_and_verifies_it(
    sandbox: Path, cli_release: Path
) -> None:
    """A cached release asset is still verified against the committed
    digest: nothing is fetched at all (there is no sidecar to fetch), the
    cached bytes are verified, and the binary installs."""
    cache = sandbox / "tarball-cache"
    cache.mkdir(exist_ok=True)
    asset = "cyclonedx-linux-musl-x64"
    shutil.copy2(cli_release / asset, cache / asset)
    log = sandbox / "wget-cli.log"
    result = _run_install(
        sandbox, "cyclonedx-cli", TARBALL_CACHE_DIR=str(cache), WGET_LOG=str(log)
    )
    assert result.returncode == 0, result.stderr
    assert (sandbox / "usr-local" / "cyclonedx").is_file()
    assert not log.exists()


def test_committed_digest_installer_fails_closed_on_a_tampered_cached_binary(
    sandbox: Path, cli_release: Path
) -> None:
    """The cached copy is never trusted: tampered cached bytes do not match
    the committed digest, the installer fails closed and installs nothing."""
    cache = sandbox / "tarball-cache"
    cache.mkdir(exist_ok=True)
    asset = "cyclonedx-linux-musl-x64"
    shutil.copy2(cli_release / asset, cache / asset)
    with (cache / asset).open("ab") as handle:
        handle.write(b"tampered")
    result = _run_install(sandbox, "cyclonedx-cli", TARBALL_CACHE_DIR=str(cache))
    assert result.returncode != 0
    assert "does not match the committed digest" in result.stdout + result.stderr
    assert not (sandbox / "usr-local" / "cyclonedx").exists()


def test_committed_digest_installer_preinstalls_the_cxx_runtime(
    sandbox: Path, cli_release: Path
) -> None:
    """Measured on the first real run (2026-12-02): the cyclonedx-linux-musl
    binary dynamically links the C++ runtime shared libraries, which the
    pinned Alpine base does not ship — the binary failed to load with
    `libstdc++.so.6: No such file or directory`. The installer preinstalls
    them at job start, before the binary is ever executed."""
    result = _run_install(sandbox, "cyclonedx-cli")
    assert result.returncode == 0, result.stderr
    log = (sandbox / "apk.log").read_text(encoding="utf-8")
    assert "add --no-cache libstdc++ libgcc" in log, log


def test_committed_digest_installer_fails_closed_when_the_runtime_preinstall_fails(
    sandbox: Path, cli_release: Path
) -> None:
    """A failed preinstall is a failed install: without the C++ runtime the
    binary cannot run, so nothing is installed and the job fails."""
    result = _run_install(sandbox, "cyclonedx-cli", APK_STUB_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "usr-local" / "cyclonedx").exists()


def test_committed_digest_installer_installs_where_no_package_manager_exists(
    sandbox: Path, cli_release: Path
) -> None:
    """Without apk on PATH the preinstall step is a no-op: the
    digest-verified binary still installs. (A host that is not Alpine must
    carry the runtime libraries another way — the Alpine job base is where
    the installer is contractually run.)"""
    (sandbox / "bin" / "apk").unlink()
    log = sandbox / "apk.log"
    result = _run_install(sandbox, "cyclonedx-cli", APK_STUB_LOG=str(log))
    assert result.returncode == 0, result.stderr
    assert (sandbox / "usr-local" / "cyclonedx").is_file()
    assert not log.exists()


def test_committed_digest_installer_preinstalls_icu(
    sandbox: Path, cli_release: Path
) -> None:
    """Measured on the first real run (2026-12-02): cyclonedx-cli is a .NET
    single-file application and .NET FailFasts without ICU (the
    localization data) — the pinned Alpine base ships none. The installer
    preinstalls `icu-libs` beside the C++ runtime, from the base's own
    package repository (the v3.24 APKINDEX carries it)."""
    result = _run_install(sandbox, "cyclonedx-cli")
    assert result.returncode == 0, result.stderr
    log = (sandbox / "apk.log").read_text(encoding="utf-8")
    assert "add --no-cache icu-libs" in log, log


def test_committed_digest_installer_stages_the_runtime_libraries(
    sandbox: Path, cli_release: Path
) -> None:
    """The isolated validation invocation (design D1 of harden-pipeline-
    isolation) runs the binary in a fresh container whose /usr/local/bin is
    the mounted bin directory: the installer stages the C++ runtime and ICU
    libraries beside the binary (LD_LIBRARY_PATH)."""
    result = _run_install(sandbox, "cyclonedx-cli")
    assert result.returncode == 0, result.stderr
    staged = {p.name for p in (sandbox / "usr-local").iterdir()}
    assert {"libstdc++.so.6", "libgcc_s.so.1", "libicuuc.so.76"} <= staged, staged


@pytest.fixture
def icu_data(sandbox: Path) -> Path:
    """The sandbox's ICU data tree, exposed for the staging tests."""
    return sandbox / "share-icu"


def test_committed_digest_installer_stages_the_icu_data_file(
    sandbox: Path, cli_release: Path, icu_data: Path
) -> None:
    """Measured on the first hardened GitHub run (2026-12-10): the pinned
    Alpine base's `icu-libs` ships only the ICU data shim (libicudata.so.78,
    ~9 KB) — the data itself is the icu-data-en package's
    /usr/share/icu/<version>/icudt78l.dat, which the .NET runtime resolves
    through ICU's own ICU_DATA search path. A fresh scan container that
    ships no /usr/share/icu aborts the binary with "Could not load ICU
    data. UErrorCode: 2" (the local reproduction: the staged libraries
    alone fail; the staged libraries plus the staged data file pass). The
    installer stages the data file flat beside the binary; the consumer
    passes ICU_DATA=/usr/local/bin."""
    result = _run_install(sandbox, "cyclonedx-cli", ICU_DATA_SRC=str(icu_data))
    assert result.returncode == 0, result.stderr
    staged = {p.name for p in (sandbox / "usr-local").iterdir()}
    assert "icudt78l.dat" in staged, staged


def test_committed_digest_installer_fails_closed_without_the_icu_data(
    sandbox: Path, cli_release: Path
) -> None:
    """The bad sample: the staging search finds no ICU data file — the
    .NET runtime cannot initialize without it, so the installer fails
    closed and installs nothing (the failure is loud in the provision
    step, not a mystery abort in the isolated scan)."""
    empty = sandbox / "empty-icu"
    empty.mkdir()
    result = _run_install(sandbox, "cyclonedx-cli", ICU_DATA_SRC=str(empty))
    assert result.returncode != 0
    assert "icu" in (result.stdout + result.stderr).lower()
    assert not (sandbox / "usr-local" / "cyclonedx").exists()


# --- committed-digest installer (regctl) ---------------------------------------
# regctl publishes no checksums sidecar either: its integrity pin is the
# committed digest in ci/common/tools/tool-versions.list (design D1 of the regctl change)
# — verified in-repo, never fetched at runtime. The tests override the digest
# entry with the fixture asset's honest sha256, so the verification is
# provable by tampering with the fixture. regctl is a static Go binary: no
# runtime-library preinstall step (the ensure_apk_packages counterpart of the
# cyclonedx installer does not exist here).


@pytest.fixture
def regctl_sandbox(tmp_path: Path) -> Path:
    """The regctl installer's minimal sandbox: lib.sh, the tool version file
    and the wget stub — no apk stub, the static binary preinstalls nothing."""
    root = tmp_path / "repo"
    (root / "ci" / "common" / "tools").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "tools" / "lib.sh",
        root / "ci" / "common" / "tools" / "lib.sh",
    )
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "tools" / "install-regctl.sh",
        root / "ci" / "common" / "tools" / "install-regctl.sh",
    )
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "tools" / "tool-versions.list",
        root / "ci" / "common" / "tools" / "tool-versions.list",
    )
    wget = root / "bin" / "wget"
    wget.write_text(_WGET_STUB, encoding="utf-8")
    wget.chmod(0o755)
    return root


@pytest.fixture
def regctl_release(regctl_sandbox: Path) -> Path:
    """A fixture regctl release: the static binary, hashed honestly, with
    the committed digest entry pointing at it."""
    release = regctl_sandbox / "release"
    release.mkdir(exist_ok=True)
    asset = release / "regctl-linux-amd64"
    asset.write_text("#!/bin/sh\necho regctl\n", encoding="utf-8")
    _set_entry(regctl_sandbox, f"REGCTL_SHA256=sha256:{_sha256(asset)}")
    return release


def test_the_regctl_release_is_pinned_in_the_single_source() -> None:
    """The promotion tool's release version and the committed digest of its
    release asset are pinned in ci/common/tools/tool-versions.list like every other
    release binary — the single source, bump version and digest together."""
    text = (REPO_ROOT / "ci" / "common" / "tools" / "tool-versions.list").read_text(encoding="utf-8")
    assert re.search(r"^REGCTL_VERSION=[0-9.]+$", text, re.MULTILINE), text
    assert re.search(r"^REGCTL_SHA256=sha256:[0-9a-f]{64}$", text, re.MULTILINE), text


def test_regctl_installer_installs_from_the_pinned_release(
    regctl_sandbox: Path, regctl_release: Path
) -> None:
    """The committed-digest pattern: the download is verified against the
    committed digest — no sidecar is fetched at runtime (the wget log holds
    the asset only) — and the static binary installs under its command name,
    with no apk package preinstall (the Go binary carries no dynamic
    runtime)."""
    installer = (
        regctl_sandbox / "ci" / "common" / "tools" / "install-regctl.sh"
    ).read_text(encoding="utf-8")
    assert "ensure_apk_packages" not in installer
    log = regctl_sandbox / "wget-regctl.log"
    result = _run_install(regctl_sandbox, "regctl", WGET_LOG=str(log))
    assert result.returncode == 0, result.stderr
    assert (regctl_sandbox / "usr-local" / "regctl").is_file()
    version = _versions()["REGCTL_VERSION"]
    assert f"regctl {version} installed" in result.stdout + result.stderr
    assert log.read_text(encoding="utf-8").splitlines() == ["regctl-linux-amd64"]


def test_regctl_installer_fails_closed_on_a_tampered_download(
    regctl_sandbox: Path, regctl_release: Path
) -> None:
    """The bad sample: the download does not match the committed digest —
    the installer exits non-zero naming the mismatch and installs nothing."""
    asset = regctl_release / "regctl-linux-amd64"
    asset.write_text("#!/bin/sh\necho tampered\n", encoding="utf-8")
    result = _run_install(regctl_sandbox, "regctl")
    assert result.returncode != 0
    assert "does not match the committed digest" in result.stdout + result.stderr
    assert not (regctl_sandbox / "usr-local" / "regctl").exists()


def test_regctl_installer_fails_closed_when_the_version_entry_is_missing(
    regctl_sandbox: Path, regctl_release: Path
) -> None:
    versions_file = regctl_sandbox / "ci" / "common" / "tools" / "tool-versions.list"
    kept = [
        line
        for line in versions_file.read_text(encoding="utf-8").splitlines()
        if not line.startswith("REGCTL_VERSION=")
    ]
    versions_file.write_text("\n".join(kept) + "\n", encoding="utf-8")
    result = _run_install(regctl_sandbox, "regctl")
    assert result.returncode != 0
    assert "missing tool version: REGCTL_VERSION" in result.stdout + result.stderr
    assert not (regctl_sandbox / "usr-local" / "regctl").exists()


@pytest.mark.parametrize(
    "digest", ["", "5d29de7d", "sha256:short", "sha256:" + "A" * 64, "not-a-digest"]
)
def test_regctl_installer_fails_closed_on_a_malformed_digest_entry(
    regctl_sandbox: Path, regctl_release: Path, digest: str
) -> None:
    _set_entry(regctl_sandbox, f"REGCTL_SHA256={digest}")
    result = _run_install(regctl_sandbox, "regctl")
    assert result.returncode != 0
    assert "REGCTL_SHA256" in result.stdout + result.stderr
    assert not (regctl_sandbox / "usr-local" / "regctl").exists()


def test_regctl_installer_takes_a_cached_binary_and_verifies_it(
    regctl_sandbox: Path, regctl_release: Path
) -> None:
    """A cached release asset is still verified against the committed
    digest: nothing is fetched at all (there is no sidecar to fetch), the
    cached bytes are verified, and the binary installs."""
    cache = regctl_sandbox / "tarball-cache"
    cache.mkdir(exist_ok=True)
    asset = "regctl-linux-amd64"
    shutil.copy2(regctl_release / asset, cache / asset)
    log = regctl_sandbox / "wget-regctl.log"
    result = _run_install(
        regctl_sandbox, "regctl", TARBALL_CACHE_DIR=str(cache), WGET_LOG=str(log)
    )
    assert result.returncode == 0, result.stderr
    assert (regctl_sandbox / "usr-local" / "regctl").is_file()
    assert not log.exists()


def test_regctl_installer_fails_closed_on_a_tampered_cached_binary(
    regctl_sandbox: Path, regctl_release: Path
) -> None:
    """The cached copy is never trusted: tampered cached bytes do not match
    the committed digest, the installer fails closed and installs nothing."""
    cache = regctl_sandbox / "tarball-cache"
    cache.mkdir(exist_ok=True)
    asset = "regctl-linux-amd64"
    shutil.copy2(regctl_release / asset, cache / asset)
    with (cache / asset).open("ab") as handle:
        handle.write(b"tampered")
    result = _run_install(
        regctl_sandbox, "regctl", TARBALL_CACHE_DIR=str(cache)
    )
    assert result.returncode != 0
    assert "does not match the committed digest" in result.stdout + result.stderr
    assert not (regctl_sandbox / "usr-local" / "regctl").exists()


def test_the_committed_digest_verification_has_one_audit_site() -> None:
    """The integrity-verification block has one audit site (design D4 of
    the degrease change): `committed_release_asset` in ci/common/tools/lib.sh; the
    committed-digest installers delegate instead of carrying their own
    sha256sum verification. The tamper behavior itself is pinned by the
    per-tool samples: a cached asset with a tampered digest fails closed
    naming the tool (test_*_fails_closed_on_a_tampered_cached_*)."""
    lib = (REPO_ROOT / "ci" / "common" / "tools" / "lib.sh").read_text(encoding="utf-8")
    assert "committed_release_asset()" in lib
    assert "cached_release_asset" not in lib
    for installer in (
        "install-regctl.sh",
        "install-cyclonedx-cli.sh",
        "install-grype.sh",
        "install-syft.sh",
        "install-cosign.sh",
        "install-cbom.sh",
    ):
        text = (REPO_ROOT / "ci" / "common" / "tools" / installer).read_text(encoding="utf-8")
        assert "committed_release_asset" in text, installer
        assert "sha256sum" not in text, installer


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
        [str(sandbox / "ci" / "common" / "wrappers" / f"{script}.sh")],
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
        'if [ "${GRYPE_STUB_WRITES_DB:-1}" = 1 ] &&'
        ' [ "${GRYPE_STUB_RC:-0}" -eq 0 ]; then'
        ' : > "$GRYPE_DB_CACHE_DIR/vulnerability.db"; fi\n'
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
    # The stamp is not the database: the reuse needs the database files the
    # stamp stands for (measured on the runs of 2026-12-04, when a cache
    # directory holding the stamp alone passed as fresh and the gate consumed
    # an empty cache).
    (cache / "vulnerability.db").write_text("db\n", encoding="utf-8")
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    assert not log.exists()
    assert stamp.read_text(encoding="utf-8").strip() == str(fresh)


def test_prefetch_downloads_when_a_fresh_stamp_holds_no_database(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    """A stamp is not a database. Measured (runs of 2026-12-04): the cache
    transports are best-effort and can hand back a directory holding the
    stamp alone — a partial restore, or a save a failed consumer job's
    post-step still wrote — and the twin that trusted the stamp published an
    empty database while reporting success. A cache directory with no file
    besides the stamp is as good as no stamp."""
    sandbox, cache = prefetch_sandbox
    stamp = cache / ".grype-db-fetched"
    fresh = _NOW - _MAX_AGE + 1
    stamp.write_text(f"{fresh}\n", encoding="utf-8")
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    assert log.is_file()
    assert stamp.read_text(encoding="utf-8").strip() == str(_NOW)


def test_prefetch_fails_when_the_update_leaves_no_database(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    """Measured (runs of 2026-12-04): `grype db update` can exit 0 without
    leaving a database in the cache dir — its 'no update available' path
    writes nothing — and the wrapper that trusted the exit code wrote the
    stamp and reported success on an empty cache. Exit 0 must mean the
    database is in the cache dir: verified after the update, before the
    stamp, fail-closed naming the empty cache."""
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(
        sandbox, "grype-db", cache, log, GRYPE_STUB_WRITES_DB="0"
    )
    assert result.returncode != 0
    assert "left no database" in result.stderr
    assert not (cache / ".grype-db-fetched").exists()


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


# --- the prefetch contract (design D2 of the degrease change) -----------------
# The verified fact travels as a tiny dotenv contract written by the same
# script, beside the same verification that already fails the job: the
# consuming preparations validate the contract instead of the database bytes.


def test_prefetch_publishes_the_verified_database_contract(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    contract = sandbox / "reports" / "grype-db-ok.env"
    assert contract.is_file()
    assert contract.read_text(encoding="utf-8").strip() == "GRYPE_DB_OK=true"


def test_prefetch_publishes_the_contract_on_a_fresh_reused_cache(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    """A reused cache is still a verified database: the prefetch job
    succeeds, so the contract attesting the database is published."""
    sandbox, cache = prefetch_sandbox
    stamp = cache / ".grype-db-fetched"
    fresh = _NOW - _MAX_AGE + 1
    stamp.write_text(f"{fresh}\n", encoding="utf-8")
    (cache / "vulnerability.db").write_text("db\n", encoding="utf-8")
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log)
    assert result.returncode == 0, result.stderr
    assert not log.exists()
    contract = sandbox / "reports" / "grype-db-ok.env"
    assert contract.is_file()
    assert contract.read_text(encoding="utf-8").strip() == "GRYPE_DB_OK=true"


def test_prefetch_publishes_no_contract_when_the_update_leaves_no_database(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    """A prefetch that produced no database publishes no contract — the job
    fails before the stamp, and the contract rides the same verification."""
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(
        sandbox, "grype-db", cache, log, GRYPE_STUB_WRITES_DB="0"
    )
    assert result.returncode != 0
    assert "left no database" in result.stderr
    assert not (cache / ".grype-db-fetched").exists()
    assert not (sandbox / "reports" / "grype-db-ok.env").exists()


def test_prefetch_publishes_no_contract_when_the_download_fails(
    prefetch_sandbox: tuple[Path, Path],
) -> None:
    sandbox, cache = prefetch_sandbox
    log = sandbox / "grype.log"
    result = _run_prefetch(sandbox, "grype-db", cache, log, stub_rc=1)
    assert result.returncode != 0
    assert not (cache / ".grype-db-fetched").exists()
    assert not (sandbox / "reports" / "grype-db-ok.env").exists()
