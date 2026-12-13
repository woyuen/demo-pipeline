"""The Semgrep rule-set builder (design D1, D4): revision resolution,
the fetch-extract-stamp flow, and the security filter.

Hermetic by construction: the clock and the fetcher are injected, the cache
is a sandbox directory, and no test touches the network.
"""

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

from gates import semgrep_rules

REPO_ROOT = Path(__file__).resolve().parents[4]

_NOW = 1_700_000_000
_PINNED_SHA = "a" * 40
_REFRESHED_SHA = "c" * 40


# A placeholder pin for configurations whose fetch never reaches the digest
# comparison (a failed download, a missing group).
_UNPINNED_TARBALL = "d" * 64


def _config(
    sha: str = _PINNED_SHA,
    tarball_sha256: str = _UNPINNED_TARBALL,
) -> semgrep_rules.RulesConfig:
    return semgrep_rules.RulesConfig(
        repo="https://github.com/semgrep/semgrep-rules",
        sha=sha,
        tarball_sha256=tarball_sha256,
        groups=("javascript", "typescript"),
        technologies=("nodejs", "express"),
    )


def _config_for(sha: str, tarball: bytes) -> semgrep_rules.RulesConfig:
    """A configuration whose committed pin is the fixture tarball's honest
    digest — the pin travels with the bytes in the tests, so a mismatch is
    provable by changing either side."""
    return _config(sha=sha, tarball_sha256=hashlib.sha256(tarball).hexdigest())


# --- the rules configuration -------------------------------------------------
# The pin is the only revision mechanism (design D3 of the degrease change):
# the rules configuration carries a mandatory SEMGREP_RULES_SHA — a missing,
# empty or malformed sha fails the load instead of resolving a revision
# through the network.


def _write_list(path: Path, sha: str = _PINNED_SHA) -> None:
    path.write_text(
        "# comment lines are ignored\n"
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        f"SEMGREP_RULES_SHA={sha}\n"
        f"SEMGREP_RULES_SHA256={_UNPINNED_TARBALL}\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )


def test_config_loads_the_list_entries_quoted_or_bare(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    _write_list(path)
    config = semgrep_rules.RulesConfig.load(path)
    assert config.repo == "https://github.com/semgrep/semgrep-rules"
    assert config.sha == _PINNED_SHA
    assert config.tarball_sha256 == _UNPINNED_TARBALL
    assert config.groups == ("javascript", "typescript")
    assert config.technologies == ("nodejs", "express")


def test_config_loads_the_committed_list(tmp_path: Path) -> None:
    config = semgrep_rules.RulesConfig.load(
        REPO_ROOT / "ci" / "common" / "semgrep" / "semgrep-rules.list"
    )
    assert config.repo == "https://github.com/semgrep/semgrep-rules"
    assert re.fullmatch(r"[0-9a-f]{40}", config.sha)
    assert re.fullmatch(r"[0-9a-f]{64}", config.tarball_sha256)
    assert config.groups == ("javascript", "typescript", "dockerfile", "generic", "yaml")
    assert "nodejs" in config.technologies


def test_config_fails_closed_on_a_malformed_entry(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    _write_list(path)
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        "SEMGREP_RULES_SHA no equals sign\n",
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="malformed entry"):
        semgrep_rules.RulesConfig.load(path)


def test_config_fails_closed_on_a_non_https_repo(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    _write_list(path)
    path.write_text(
        "SEMGREP_RULES_REPO=http://github.com/semgrep/semgrep-rules\n",
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_REPO"):
        semgrep_rules.RulesConfig.load(path)


def test_config_fails_closed_on_a_missing_group_list(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        f"SEMGREP_RULES_SHA={_PINNED_SHA}\n"
        f"SEMGREP_RULES_SHA256={_UNPINNED_TARBALL}\n",
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_GROUPS"):
        semgrep_rules.RulesConfig.load(path)


def test_config_fails_closed_on_a_missing_sha(tmp_path: Path) -> None:
    """The pin is the only revision mechanism (design D3 of the degrease
    change): a rules configuration without a recorded sha fails the load
    instead of resolving one through the network."""
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_SHA"):
        semgrep_rules.RulesConfig.load(path)


def test_config_fails_closed_on_an_empty_sha(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        "SEMGREP_RULES_SHA=\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_SHA"):
        semgrep_rules.RulesConfig.load(path)


def test_pinned_sha_must_be_a_git_object_id(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n'
        "SEMGREP_RULES_SHA=main\n",
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_SHA"):
        semgrep_rules.RulesConfig.load(path)


# --- the tarball's committed byte-level pin (close-audit-findings) -------------
# The revision sha is a reference, not a checksum: the recorded tarball
# digest (SEMGREP_RULES_SHA256) is the byte-level pin the builder compares
# the fetched bytes against, failing closed naming the pin.


def test_config_fails_closed_on_a_missing_tarball_digest(tmp_path: Path) -> None:
    """The pin is mandatory: a rules configuration without a recorded
    tarball digest has no byte-level check and fails the load."""
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        f"SEMGREP_RULES_SHA={_PINNED_SHA}\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_SHA256"):
        semgrep_rules.RulesConfig.load(path)


def test_config_fails_closed_on_a_malformed_tarball_digest(tmp_path: Path) -> None:
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        f"SEMGREP_RULES_SHA={_PINNED_SHA}\n"
        "SEMGREP_RULES_SHA256=not-a-digest\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    with pytest.raises(
        semgrep_rules.RulesError, match="malformed SEMGREP_RULES_SHA256"
    ):
        semgrep_rules.RulesConfig.load(path)


def test_a_mismatched_tarball_fails_closed_naming_the_pin(tmp_path: Path) -> None:
    """The bad sample: the fetched bytes do not match the committed
    SEMGREP_RULES_SHA256 pin — the builder fails closed naming the pin,
    extracts nothing, and stamps no cache entry."""
    path = tmp_path / "semgrep-rules.list"
    path.write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        f"SEMGREP_RULES_SHA={_PINNED_SHA}\n"
        f"SEMGREP_RULES_SHA256={'d' * 64}\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    config = semgrep_rules.RulesConfig.load(path)
    tarball = _make_tarball(
        _REFRESHED_SHA,
        {
            "javascript/security/cors.yaml": _RULE_YAML,
            "typescript/security/xss.yaml": _RULE_YAML,
        },
    )

    with pytest.raises(semgrep_rules.RulesError, match="SEMGREP_RULES_SHA256"):
        semgrep_rules.fetch_and_extract(
            config, tmp_path, _REFRESHED_SHA, _tarball_fetcher(tarball)
        )

    # No extraction, no stamp, no staging tarball: the mismatched fetch
    # leaves the cache exactly as it was (empty).
    assert not (tmp_path / _REFRESHED_SHA).exists()
    assert not (tmp_path / "download.tar.gz").exists()
    assert list(tmp_path.rglob(".ok")) == []


# --- fetch, extract, and stamp ------------------------------------------------

_RULE_YAML = """\
rules:
  - id: test-rule
    languages: [javascript]
    message: demo
    severity: ERROR
    pattern: eval($X)
"""


def _make_tarball(sha: str, files: dict[str, str]) -> bytes:
    """An upstream-style tarball: everything under semgrep-rules-<sha>/."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, content in files.items():
            data = content.encode(encoding="utf-8")
            info = tarfile.TarInfo(f"semgrep-rules-{sha}/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def _tarball_fetcher(tarball: bytes):
    def fetch(url: str) -> bytes:
        assert url == (
            "https://github.com/semgrep/semgrep-rules"
            f"/archive/{_REFRESHED_SHA}.tar.gz"
        )
        return tarball

    return fetch


def test_tarball_is_extracted_into_the_cache(tmp_path: Path) -> None:
    tarball = _make_tarball(
        _REFRESHED_SHA,
        {
            "javascript/security/cors.yaml": _RULE_YAML,
            "typescript/security/xss.yaml": _RULE_YAML,
            "generic/quality/not-a-group.yaml": _RULE_YAML,
        },
    )

    digest = semgrep_rules.fetch_and_extract(
        _config_for(_REFRESHED_SHA, tarball), tmp_path, _REFRESHED_SHA, _tarball_fetcher(tarball)
    )

    cache = tmp_path / _REFRESHED_SHA
    assert (cache / "javascript" / "security" / "cors.yaml").is_file()
    assert (cache / "typescript" / "security" / "xss.yaml").is_file()
    assert not (cache / "generic").exists()
    assert digest == hashlib.sha256(tarball).hexdigest()
    # The staging tarball does not survive the build.
    assert not (tmp_path / "download.tar.gz").exists()


def test_rebuild_replaces_a_stale_cache_entry(tmp_path: Path) -> None:
    cache = tmp_path / _REFRESHED_SHA
    cache.mkdir()
    (cache / "javascript").mkdir()
    (cache / "javascript" / "stale.yaml").write_text("stale\n", encoding="utf-8")
    tarball = _make_tarball(
        _REFRESHED_SHA,
        {
            "javascript/security/cors.yaml": _RULE_YAML,
            "typescript/security/xss.yaml": _RULE_YAML,
        },
    )

    semgrep_rules.fetch_and_extract(
        _config_for(_REFRESHED_SHA, tarball), tmp_path, _REFRESHED_SHA, _tarball_fetcher(tarball)
    )

    assert not (cache / "javascript" / "stale.yaml").exists()
    assert (cache / "typescript" / "security" / "xss.yaml").is_file()


def test_stamp_keeps_its_fields(tmp_path: Path) -> None:
    tarball = _make_tarball(
        _REFRESHED_SHA,
        {
            "javascript/security/cors.yaml": _RULE_YAML,
            "typescript/security/xss.yaml": _RULE_YAML,
        },
    )
    cache = tmp_path / _REFRESHED_SHA
    digest = semgrep_rules.fetch_and_extract(
        _config_for(_REFRESHED_SHA, tarball), tmp_path, _REFRESHED_SHA, _tarball_fetcher(tarball)
    )
    semgrep_rules.write_stamp(
        cache, _REFRESHED_SHA, "cached", digest, _config(), _NOW
    )

    assert (cache / ".ok").read_text(encoding="utf-8") == (
        f"sha={_REFRESHED_SHA}\n"
        "version=cached\n"
        f"tarball_sha256={hashlib.sha256(tarball).hexdigest()}\n"
        "groups=javascript typescript\n"
        "technologies=nodejs express\n"
        "fetched=2023-11-14T22:13:20Z\n"
    )


def test_failed_download_leaves_no_stamp_and_fails_closed(tmp_path: Path) -> None:
    def fetch(url: str) -> bytes:
        raise OSError("connection refused")

    with pytest.raises(
        semgrep_rules.RulesError,
        match="unreachable rules source \\(https://github.com/semgrep/semgrep-rules\\)",
    ):
        semgrep_rules.fetch_and_extract(_config(), tmp_path, _REFRESHED_SHA, fetch)

    # No cache entry, no stamp, no staging tarball: the failed download
    # leaves the cache exactly as it was (empty).
    assert not (tmp_path / _REFRESHED_SHA).exists()
    assert not (tmp_path / "download.tar.gz").exists()
    stamps = list(tmp_path.rglob(".ok"))
    assert stamps == []


def test_missing_group_fails_closed_naming_the_group(tmp_path: Path) -> None:
    tarball = _make_tarball(
        _REFRESHED_SHA, {"javascript/security/cors.yaml": _RULE_YAML}
    )
    with pytest.raises(
        semgrep_rules.RulesError, match="group 'typescript' not found in"
    ):
        semgrep_rules.fetch_and_extract(
            _config_for(_REFRESHED_SHA, tarball), tmp_path, _REFRESHED_SHA, _tarball_fetcher(tarball)
        )


def test_path_traversal_member_fails_closed(tmp_path: Path) -> None:
    tarball = _make_tarball(
        _REFRESHED_SHA, {"javascript/security/../../escape.yaml": _RULE_YAML}
    )
    with pytest.raises(semgrep_rules.RulesError, match="escape.yaml"):
        semgrep_rules.fetch_and_extract(
            _config_for(_REFRESHED_SHA, tarball), tmp_path, _REFRESHED_SHA, _tarball_fetcher(tarball)
        )
    assert not (tmp_path / "escape.yaml").exists()


# --- the security filter ------------------------------------------------------

_TECHNOLOGIES = ("nodejs", "express")


def _rule_yaml(
    rule_id: str,
    *,
    category: str | None = "security",
    technology: str | None = None,
) -> str:
    meta = ""
    if category is not None:
        meta += f"\n      category: {category}"
    if technology is not None:
        meta += f"\n      technology: {technology}"
    return (
        "rules:\n"
        f"  - id: {rule_id}\n"
        "    languages: [javascript]\n"
        "    message: demo\n"
        "    severity: ERROR\n"
        "    pattern: eval($X)\n"
        f"    metadata:{meta}\n"
    )


def _cache_tree(tmp_path: Path, files: dict[str, str]) -> Path:
    cache = tmp_path / "cache"
    for name, content in files.items():
        path = cache / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return cache


def test_only_security_category_rules_survive(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cache = _cache_tree(
        tmp_path,
        {
            "javascript/security/injection.yaml": _rule_yaml("injection"),
            "javascript/correctness/style.yaml": _rule_yaml(
                "style", category="correctness"
            ),
            "javascript/dockerfile/quality.yaml": _rule_yaml(
                "lint", category=None  # no metadata block at all
            ),
            "javascript/security/README.txt": "not yaml at all\n",
        },
    )

    filtered, total = semgrep_rules.filter_rules(cache, _TECHNOLOGIES)
    out = semgrep_rules.write_rules_json(cache, filtered, total)

    assert [rule["id"] for rule in filtered] == ["injection"]
    assert total == 3
    assert (cache / "rules.json").is_file()
    assert out == cache / "rules.json"
    stderr = capsys.readouterr().err
    assert "filtered 3 rules -> 1 (JSON)" in stderr


def test_technology_allowlist_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cache = _cache_tree(
        tmp_path,
        {
            "javascript/security/react.yaml": _rule_yaml(
                "react", technology="react"
            ),
            "javascript/security/mixed.yaml": _rule_yaml(
                "mixed", technology="[nodejs, react]"
            ),
            "javascript/security/agnostic.yaml": _rule_yaml("agnostic"),
        },
    )

    filtered, _ = semgrep_rules.filter_rules(cache, _TECHNOLOGIES)
    semgrep_rules.write_rules_json(cache, filtered, len(filtered))

    assert [rule["id"] for rule in filtered] == ["agnostic", "mixed"]


def test_duplicate_ids_are_disambiguated_deterministically(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cache = _cache_tree(
        tmp_path,
        {
            "typescript/security/dup.yaml": _rule_yaml("same-id"),
            "javascript/security/dup.yaml": _rule_yaml("same-id"),
            "javascript/security/dup2.yaml": _rule_yaml("same-id"),
        },
    )

    filtered, _ = semgrep_rules.filter_rules(cache, _TECHNOLOGIES)
    semgrep_rules.write_rules_json(cache, filtered, len(filtered))

    assert [rule["id"] for rule in filtered] == [
        "same-id",
        "same-id.2",
        "same-id.3",
    ]


def test_unparsable_files_are_skipped_with_a_stderr_note(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken.yaml"
    broken.write_text("rules: [unclosed\n", encoding="utf-8")
    cache = _cache_tree(
        tmp_path, {"javascript/security/ok.yaml": _rule_yaml("injection")}
    )
    broken.rename(cache / "javascript" / "security" / "broken.yaml")

    filtered, total = semgrep_rules.filter_rules(cache, _TECHNOLOGIES)
    semgrep_rules.write_rules_json(cache, filtered, total)

    assert [rule["id"] for rule in filtered] == ["injection"]
    stderr = capsys.readouterr().err
    assert "skipping unparsable" in stderr
    assert "broken.yaml" in stderr


def test_empty_result_fails_closed_naming_the_outcome(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cache = _cache_tree(
        tmp_path,
        {
            "javascript/correctness/style.yaml": _rule_yaml(
                "style", category="correctness"
            ),
        },
    )

    filtered, total = semgrep_rules.filter_rules(cache, _TECHNOLOGIES)
    assert filtered == []
    assert total == 1
    with pytest.raises(
        semgrep_rules.RulesError, match="no rule matched; adjust groups/technologies"
    ):
        semgrep_rules.write_rules_json(cache, filtered, total)


# --- the wrapper (subprocess, the ci/common/wrappers/run-sast.sh contract) --------------------

_GATE_MODULES = ("__init__.py", "contracts.py", "semgrep_rules.py")


@pytest.fixture
def wrapper_sandbox(tmp_path: Path) -> Path:
    """A minimal repository: the real wrapper, the real module, the pin file."""
    root = tmp_path / "repo"
    (root / "ci" / "common" / "gates").mkdir(parents=True)
    (root / "ci" / "common" / "semgrep").mkdir(parents=True)
    for module in _GATE_MODULES:
        shutil.copy2(
            REPO_ROOT / "ci" / "common" / "gates" / module, root / "ci" / "common" / "gates" / module
        )
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "semgrep" / "semgrep-rules.sh",
        root / "ci" / "common" / "semgrep" / "semgrep-rules.sh",
    )
    (root / "ci" / "common" / "semgrep" / "semgrep-rules.sh").chmod(0o755)
    (root / "ci" / "common" / "semgrep" / "semgrep-rules.list").write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        f"SEMGREP_RULES_SHA={_PINNED_SHA}\n"
        f"SEMGREP_RULES_SHA256={_UNPINNED_TARBALL}\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    return root


def _run_wrapper(
    sandbox: Path, **env_extra: str
) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "semgrep" / "semgrep-rules.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def test_wrapper_prints_the_rules_json_path_and_exits_zero(
    wrapper_sandbox: Path,
) -> None:
    """The stdout contract ci/common/wrappers/run-sast.sh consumes: the printed rules.json path."""
    entry = wrapper_sandbox / "ci/cache/semgrep-cache" / "semgrep-rules" / _PINNED_SHA
    entry.mkdir(parents=True)
    (entry / ".ok").write_text("sha=stale-content\n", encoding="utf-8")
    rules_json = entry / "rules.json"
    rules_json.write_text('{"rules": []}\n', encoding="utf-8")

    result = _run_wrapper(wrapper_sandbox)

    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{rules_json}\n"


def test_wrapper_fails_closed_on_a_missing_sha_without_fetching(
    wrapper_sandbox: Path,
) -> None:
    """The bad sample: a rules configuration without a recorded sha fails
    the wrapper closed, naming the mandatory pin — no revision is ever
    resolved through the network (design D3 of the degrease change)."""
    (wrapper_sandbox / "ci" / "common" / "semgrep" / "semgrep-rules.list").write_text(
        "SEMGREP_RULES_REPO=https://github.com/semgrep/semgrep-rules\n"
        'SEMGREP_RULES_GROUPS="javascript typescript"\n'
        'SEMGREP_RULES_TECHNOLOGIES="nodejs express"\n',
        encoding="utf-8",
    )
    # Refused local proxy: nothing may even try to fetch.
    refused = "http://127.0.0.1:1"

    result = _run_wrapper(wrapper_sandbox, https_proxy=refused, no_proxy="")

    assert result.returncode != 0
    assert "SEMGREP_RULES_SHA" in result.stderr
    assert "unreachable" not in result.stderr
    assert not (wrapper_sandbox / "ci/cache/semgrep-cache").exists() or not any(
        (wrapper_sandbox / "ci/cache/semgrep-cache").rglob("*.ok")
    )


def test_wrapper_fails_closed_on_a_cold_pinned_cache_without_a_name_error(
    wrapper_sandbox: Path,
) -> None:
    """Regression (observed in CI): the module's __main__ block sat above
    the fetch-and-extract helpers, so a cold cache with a pinned sha
    reached build_rule_set before those names existed — a NameError
    traceback instead of the builder's own fail-closed message. A warm
    cache (the local hooks' usual case) returned early and hid the bug."""
    # Refused local proxy: the tarball fetch fails immediately, no network.
    refused = "http://127.0.0.1:1"

    result = _run_wrapper(wrapper_sandbox, https_proxy=refused, no_proxy="")

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "NameError" not in result.stderr
    assert "unreachable rules source" in result.stderr


# --- the repository-owned image-pinning rule (pipeline-images.yml) --------------

# The rule targets both adapters: the GitLab `image:` lines and, since the
# GitHub adapter, the workflow's `container:` images and its runtime-invoked
# images. Hermetic enforcement runs the rule's OWN patterns and regexes over
# sample documents: a minimal evaluator for exactly the pattern vocabulary the
# rule uses (KEY: $VAR shapes parsed as YAML, metavariable-regex filters, and
# the pattern-either / patterns composites). The real enforcement is the SAST
# gate's semgrep run; this suite pins the rule's semantics offline, so a
# weakened pattern or regex cannot pass it.

_IMAGE_RULES_FILE = REPO_ROOT / "ci" / "common" / "semgrep" / "pipeline-images.yml"


def _image_rules() -> list[dict]:
    doc = yaml.safe_load(_IMAGE_RULES_FILE.read_text(encoding="utf-8"))
    return doc["rules"]


def _pattern_shape(pattern: str) -> object:
    """A pattern string parses as YAML; a $VAR leaf is a wildcard."""
    return yaml.safe_load(pattern)


def _shape_matches(shape: object, node: object, bindings: dict[str, str]) -> bool:
    if isinstance(shape, str) and re.fullmatch(r"\$[A-Z][A-Z0-9_]*", shape):
        if isinstance(node, str):
            bindings[shape[1:]] = node
            return True
        return False
    if isinstance(shape, dict):
        if not isinstance(node, dict):
            return False
        return all(
            key in node and _shape_matches(value, node[key], bindings)
            for key, value in shape.items()
        )
    return shape == node


def _find_matches(shape: object, node: object):
    """Every binding set for which the pattern shape holds at some node."""
    if isinstance(node, dict):
        bindings: dict[str, str] = {}
        if _shape_matches(shape, node, bindings):
            yield bindings
        for value in node.values():
            yield from _find_matches(shape, value)
    elif isinstance(node, list):
        for item in node:
            yield from _find_matches(shape, item)


def _regex_holds(clause: dict, bindings: dict[str, str]) -> bool:
    metavariable = clause["metavariable-regex"]["metavariable"].lstrip("$")
    if metavariable not in bindings:
        return False
    return (
        re.search(clause["metavariable-regex"]["regex"], bindings[metavariable])
        is not None
    )


def _eval_clause(clause: dict, node: object):
    kind = next(key for key in ("pattern-either", "patterns", "pattern") if key in clause)
    if kind == "pattern-either":
        for branch in clause["pattern-either"]:
            yield from _eval_clause(branch, node)
    elif kind == "pattern":
        yield from _find_matches(_pattern_shape(clause["pattern"]), node)
    else:  # patterns: the pattern clauses produce, the regex clauses filter
        producers = [
            sub for sub in clause["patterns"] if "metavariable-regex" not in sub
        ]
        filters = [
            sub for sub in clause["patterns"] if "metavariable-regex" in sub
        ]
        for producer in producers:
            for bindings in _eval_clause(producer, node):
                if all(_regex_holds(f, bindings) for f in filters):
                    yield bindings


def _findings(sample: str) -> list[str]:
    """The rule ids the image-pinning rule fires on the sample document."""
    doc = yaml.safe_load(sample)
    findings: list[str] = []
    for rule in _image_rules():
        for _ in _eval_clause({"patterns": rule["patterns"]}, doc):
            findings.append(rule["id"])
    return findings


# GitHub-workflow samples.


def test_a_bare_tag_github_container_image_is_refused() -> None:
    findings = _findings(
        """\
jobs:
  check-digests:
    runs-on: ubuntu-24.04
    container: python:3.13-slim
    steps: []
"""
    )
    assert findings == ["gitlab-ci-image-tag-digest"]


def test_a_bare_tag_image_invoked_through_the_runtime_is_refused() -> None:
    findings = _findings(
        """\
jobs:
  grype-db:
    runs-on: ubuntu-24.04
    steps:
      - name: Prefetch the Grype vulnerability database in the pinned image
        run: |
          docker run --rm \\
            --volume "$PWD":/work:ro \\
            --volume "$PWD/ci/cache/grypedb":/work/ci/cache/grypedb \\
            --workdir /work \\
            alpine:3.24.2 \\
            sh -c 'ci/common/tools/install-grype.sh && ci/common/wrappers/grype-db.sh'
"""
    )
    assert findings == ["gitlab-ci-image-tag-digest"]


def test_env_referenced_and_digest_pinned_github_images_pass() -> None:
    findings = _findings(
        """\
env:
  PYTHON_IMAGE: python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
  ALPINE_IMAGE: alpine:3.24.2@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6
jobs:
  check-digests:
    runs-on: ubuntu-24.04
    container: ${{ env.PYTHON_IMAGE }}
    steps: []
  grype-db:
    runs-on: ubuntu-24.04
    steps:
      - name: Prefetch the Grype vulnerability database in the pinned image
        run: |
          docker run --rm \\
            --volume "$PWD":/work:ro \\
            --volume "$PWD/ci/cache/grypedb":/work/ci/cache/grypedb \\
            --workdir /work \\
            "$ALPINE_IMAGE" \\
            sh -c 'ci/common/tools/install-grype.sh && ci/common/wrappers/grype-db.sh'
"""
    )
    assert findings == []


def test_a_job_key_merely_containing_container_is_not_flagged() -> None:
    findings = _findings(
        """\
jobs:
  container-scan:
    runs-on: ubuntu-24.04
    steps:
      - run: ci/common/wrappers/run-container-scan.sh
"""
    )
    assert findings == []


# The committed workflows carry only digest-pinned references.


def test_the_committed_workflows_carry_no_bare_image() -> None:
    for name in ("ci", "analysis", "supply-chain"):
        findings = _findings(
            (REPO_ROOT / ".github" / "workflows" / f"{name}.yml").read_text(
                encoding="utf-8"
            )
        )
        assert findings == [], (name, findings)


# GitLab samples (the rule's original reach, kept as the patterns are
# restructured to cover the second adapter).


def test_a_bare_tag_gitlab_image_is_refused() -> None:
    findings = _findings(
        """\
lint:
  image: python:3.13-slim
  script: []
"""
    )
    assert findings == ["gitlab-ci-image-tag-digest"]


def test_a_bare_tag_gitlab_name_image_is_refused() -> None:
    findings = _findings(
        """\
secrets:
  image:
    name: ghcr.io/mongodb/kingfisher:2.6.0
    entrypoint: [""]
  script: []
"""
    )
    assert findings == ["gitlab-ci-image-tag-digest"]


def test_gitlab_variable_and_digest_pinned_images_pass() -> None:
    findings = _findings(
        """\
lint:
  image: $NODE_IMAGE
  script: []
secrets:
  image:
    name: $KINGFISHER_IMAGE
    entrypoint: [""]
  script: []
grype-db:
  image: alpine:3.24.2@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6
  script: []
"""
    )
    assert findings == []


def test_a_job_key_merely_containing_image_is_not_flagged() -> None:
    findings = _findings(
        """\
jobs:
  image-build:
    stage: build
    script:
      - ci/common/wrappers/run-docker-build.sh
"""
    )
    assert findings == []
