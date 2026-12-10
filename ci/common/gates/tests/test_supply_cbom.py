"""The CBOM chain: the three execution wrappers and the merge preparation
(design D4, D5).

The repository pass (`ci/common/wrappers/run-cbom-repo.sh`) and the image pass
(`ci/common/wrappers/run-cbom-image.sh`) are merged trivial pairs like the catalogue: the
wrappers guard the trivial inputs they consume fail-closed (naming what is
missing) and compose their tool argv themselves — no preparation job, no
contract dotenv. The merge pass consumes the contract the cbom preparation
writes: the wrapper word-splits exactly that argv, runs the merge and the
validate, and guards its own outputs. Hermetically: every tool is a stub on
PATH; no registry, no network.
"""

import base64
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from gates import supply_chain
from gates.contracts import ContractError

REPO_ROOT = Path(__file__).resolve().parents[4]

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

_REPO_CBOM = (
    '{"bomFormat": "CycloneDX", "specVersion": "1.6",'
    ' "metadata": {"component": {"name": "demo-pipeline"}},'
    ' "components": [{"name": "rsa-2048-key", "type": "cryptographic-asset"}]}\n'
)

_CBOM_STUB = """\
#!/bin/sh
# Stub cdxgen `cbom`: records every invocation and writes the canned output
# named by -o, unless CBOM_STUB_OMIT asks it to write nothing (or only
# whitespace: the empty-document bad sample).
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
prev=
for arg in "$@"; do
  case $prev in
    -o) out=$arg ;;
  esac
  prev=$arg
done
# A failed run writes nothing: the partial-document case is the no-output
# bad sample.
case "${CBOM_STUB_RC:-0}" in 0) ;; *) exit "$CBOM_STUB_RC" ;; esac
case "${CBOM_STUB_OUTPUT:-full}" in
  full) printf '%s\\n' "$CBOM_STUB_DOC" >"$out" ;;
  empty) printf '   \\n' >"$out" ;;
  none) : ;;
esac
exit 0
"""

# Stub CBOMkit-theia: the image scanner writes its CycloneDX document to
# standard output (logs go to standard error). It exits 0 even when it
# fails — the wrapper must never trust the exit code. THEIA_STUB_OUTPUT
# controls the document (full / empty / none); it records the DOCKER_CONFIG
# value and the config file's contents (base64-encoded, so the recorded log
# can never carry the password raw) for the credential-plumbing assertions.
_THEIA_STUB = """\
#!/bin/sh
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
if [ -n "${DOCKER_CONFIG:-}" ]; then
  printf 'docker-config-set: %s\\n' "$DOCKER_CONFIG" >>"$STUB_LOG"
  printf 'docker-config-content: %s\\n' \\
    "$(base64 "$DOCKER_CONFIG/config.json" 2>/dev/null | tr -d '\\n' || printf 'absent')" >>"$STUB_LOG"
else
  printf 'docker-config-unset\\n' >>"$STUB_LOG"
fi
# A failed run writes nothing: the failure mode is logged, not published.
case "${THEIA_STUB_RC:-0}" in 0) ;; *) exit "$THEIA_STUB_RC" ;; esac
case "${THEIA_STUB_OUTPUT:-full}" in
  full) printf '%s\\n' "$THEIA_STUB_DOC" ;;
  empty) printf '   \\n' ;;
  none) : ;;
esac
exit 0
"""

# Stub cyclonedx-cli: the merge subcommand writes the canned document to
# the --output-file argument (or nothing: the bad sample); the validate
# subcommand is the schema verdict, controlled by CYCLI_STUB_VALIDATE_RC.
_CYCLI_STUB = """\
#!/bin/sh
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  merge)
    case "${CYCLI_STUB_RC:-0}" in 0) ;; *) exit "$CYCLI_STUB_RC" ;; esac
    case "${CYCLI_STUB_MERGE_OUTPUT:-full}" in
      full)
        prev=
        for arg in "$@"; do
          case $prev in
            --output-file) out=$arg ;;
          esac
          prev=$arg
        done
        case "${CYCLI_STUB_DOC_MODE:-full}" in
          full) printf '%s\\n' "$CYCLI_STUB_DOC" >"$out" ;;
          empty) printf '   \\n' >"$out" ;;
          none) : ;;
        esac
        ;;
      none) : ;;
    esac
    exit 0
    ;;
  validate)
    exit "${CYCLI_STUB_VALIDATE_RC:-0}"
    ;;
esac
exit 1
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "tools").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "common" / "tools" / "lib.sh",
        root / "ci" / "common" / "tools" / "lib.sh")
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-cbom-repo.sh", root / "ci" / "common" / "wrappers" / "run-cbom-repo.sh")
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "wrappers" / "run-cbom-image.sh", root / "ci" / "common" / "wrappers" / "run-cbom-image.sh"
    )
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "wrappers" / "run-cbom-merge.sh", root / "ci" / "common" / "wrappers" / "run-cbom-merge.sh"
    )
    cbom = root / "bin" / "cbom"
    cbom.write_text(
        _CBOM_STUB.replace("$CBOM_STUB_DOC", _REPO_CBOM), encoding="utf-8"
    )
    cbom.chmod(0o755)
    theia = root / "bin" / "cbomkit-theia"
    theia.write_text(
        _THEIA_STUB.replace("$THEIA_STUB_DOC", _THEIA_DOC), encoding="utf-8"
    )
    theia.chmod(0o755)
    cycli = root / "bin" / "cyclonedx"
    cycli.write_text(_CYCLI_STUB.replace("$CYCLI_STUB_DOC", _MERGED_CBOM), encoding="utf-8")
    cycli.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(sandbox / "cbom.log"),
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-cbom-repo.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "cbom.log").read_text(encoding="utf-8").splitlines()


# --- repository pass ---------------------------------------------------------


def test_wrapper_scans_the_checkout_with_the_pinned_argv(sandbox: Path) -> None:
    """The wrapper composes the argv itself: exactly the pinned output and
    spec version, over the checkout (`.`), with no flags of its own."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert _argv_log(sandbox) == ["-o reports/cbom.repo.cdx.json --spec-version 1.6 ."], (
        _argv_log(sandbox)
    )
    assert (sandbox / "reports" / "cbom.repo.cdx.json").is_file()


def test_wrapper_propagates_a_failed_tool_exit(sandbox: Path) -> None:
    """cdxgen's own non-zero exit is trustworthy: it is the verdict."""
    result = _run_wrapper(sandbox, CBOM_STUB_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "reports" / "cbom.repo.cdx.json").exists()


def test_wrapper_fails_closed_when_no_document_is_written(sandbox: Path) -> None:
    """The bad sample: the tool exits 0 but writes nothing — the pass fails
    closed naming the missing document instead of publishing silence."""
    result = _run_wrapper(sandbox, CBOM_STUB_OUTPUT="none")
    assert result.returncode != 0
    assert "cbom.repo.cdx.json" in result.stderr


def test_wrapper_fails_closed_on_an_empty_document(sandbox: Path) -> None:
    """The bad sample: the tool writes whitespace only — the same
    silent-failure mode, failed closed naming the document."""
    result = _run_wrapper(sandbox, CBOM_STUB_OUTPUT="empty")
    assert result.returncode != 0
    assert "cbom.repo.cdx.json" in result.stderr


# --- image pass ----------------------------------------------------------------

_THEIA_DOC = (
    '{"bomFormat": "CycloneDX", "specVersion": "1.6",'
    ' "serialNumber": "urn:uuid:0000-0000",'
    ' "components": [{"name": "rsa-2048-key", "type": "cryptographic-asset"}]}\n'
)


def _image_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(sandbox / "theia.log"),
        # The adapter pins the tool path of the theia image (measured:
        # /app/cbomkit-theia is the image's entrypoint and not on the
        # shell's PATH); the stub stands in here.
        "CBOMKIT_THEIA_BIN": "cbomkit-theia",
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
    }
    env.update(extra)
    return env


def _run_image_wrapper(
    sandbox: Path, **env_extra: str
) -> subprocess.CompletedProcess[str]:
    env = _image_env(sandbox)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-cbom-image.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _theia_argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "theia.log").read_text(encoding="utf-8").splitlines()


def test_image_wrapper_scans_the_staged_digest(sandbox: Path) -> None:
    """The invocation addresses the recorded digest, never a tag: the
    staged digest is the only address, and the redirect lands the document."""
    result = _run_image_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_theia_argv_log(sandbox))
    assert f"image {IMAGE_PATH}@{DIGEST}" in argv
    assert ":staging" not in argv
    assert (sandbox / "reports" / "cbom.image.cdx.json").is_file()


@pytest.mark.parametrize(
    "variable",
    [
        "IMAGE_DIGEST",
        "CI_REGISTRY",
        "CI_REGISTRY_IMAGE",
        "CI_REGISTRY_USER",
        "CI_REGISTRY_PASSWORD",
    ],
)
def test_image_wrapper_fails_closed_on_a_missing_input_naming_it(
    sandbox: Path, variable: str
) -> None:
    result = _run_image_wrapper(sandbox, **{variable: ""})
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "theia.log").exists()


def test_image_wrapper_rejects_a_digest_that_is_not_a_sha256_identity(
    sandbox: Path,
) -> None:
    """The recorded digest arrives through the dotenv report; a malformed
    one fails the pass closed before the registry is contacted."""
    for bad in ("staging", "not-a-digest", f"sha256:{'a' * 63}", f"sha256:{'A' * 64}"):
        result = _run_image_wrapper(sandbox, IMAGE_DIGEST=bad)
        assert result.returncode != 0, bad
        assert "IMAGE_DIGEST" in result.stderr
        assert not (sandbox / "theia.log").exists()


def test_image_wrapper_requires_the_pinned_tool_path(sandbox: Path) -> None:
    """The tool path is a fact of the pinned image (measured: theia lives
    at /app/cbomkit-theia, its entrypoint, off the shell's PATH): the
    adapter pins it through CBOMKIT_THEIA_BIN, and without it the wrapper
    fails closed naming the variable, before any tool runs."""
    result = _run_image_wrapper(sandbox, CBOMKIT_THEIA_BIN="")
    assert result.returncode != 0
    assert "CBOMKIT_THEIA_BIN" in result.stderr
    assert not (sandbox / "theia.log").exists()


def test_image_wrapper_invokes_the_pinned_tool(sandbox: Path) -> None:
    """The invocation carries the pinned tool path: the image's tool at its
    measured location, not a PATH guess."""
    bin_dir = sandbox / "imagedir"
    bin_dir.mkdir()
    stub = bin_dir / "theia-tool"
    shutil.copy2(sandbox / "bin" / "cbomkit-theia", stub)
    stub.chmod(0o755)
    result = _run_image_wrapper(sandbox, CBOMKIT_THEIA_BIN=str(stub))
    assert result.returncode == 0, result.stderr
    argv = _theia_argv_log(sandbox)
    assert any(f"image {IMAGE_PATH}@{DIGEST}" in line for line in argv)


def test_image_wrapper_reaches_the_registry_through_a_job_local_auth_file(
    sandbox: Path,
) -> None:
    """The credentials reach theia through a job-local DOCKER_CONFIG auth
    file: the password is in no argument (asserted against the stub's
    recorded argv) and never a log line or contract value."""
    result = _run_image_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    lines = _theia_argv_log(sandbox)
    docker_config = next(
        line for line in lines if line.startswith("docker-config-set: ")
    )
    assert docker_config.removeprefix("docker-config-set: ") not in ("", ".")
    content = next(
        line for line in lines if line.startswith("docker-config-content: ")
    ).removeprefix("docker-config-content: ")
    config = base64.b64decode(content).decode("utf-8")
    assert '"auths"' in config
    assert f'"{REGISTRY}"' in config
    assert '"ci-user"' in config
    assert SECRET in config  # the authfile itself is where the password lives
    # ... and nowhere else: not in an argument, not in the wrapper's output.
    assert SECRET not in " ".join(
        line
        for line in lines
        if not line.startswith(("docker-config-content", "docker-config-set"))
    )
    assert SECRET not in result.stdout + result.stderr
    # The job-local credential directory is removed when the pass ends.
    config_dir = docker_config.removeprefix("docker-config-set: ")
    assert not Path(config_dir).exists()

def test_image_wrapper_fails_closed_when_theia_writes_nothing(sandbox: Path) -> None:
    """The bad sample (theia's silent-failure mode): the tool logs its
    failure and exits 0 without writing a document — the wrapper fails
    closed naming the missing document, never trusting the exit code. The
    redirect's empty file stays behind as failure evidence (when: always),
    but the pass exits non-zero instead of accepting it."""
    result = _run_image_wrapper(sandbox, THEIA_STUB_OUTPUT="none")
    assert result.returncode != 0
    assert "cbom.image.cdx.json" in result.stderr
    assert not (sandbox / "reports" / "cbom.image.cdx.json").read_text(
        encoding="utf-8"
    ).strip()


def test_image_wrapper_fails_closed_on_an_empty_document(sandbox: Path) -> None:
    result = _run_image_wrapper(sandbox, THEIA_STUB_OUTPUT="empty")
    assert result.returncode != 0
    assert "cbom.image.cdx.json" in result.stderr


def test_image_wrapper_propagates_a_failed_tool_exit(sandbox: Path) -> None:
    """The exit code is not the verdict, but a non-zero exit is still a
    failed job — nothing later runs, and nothing valid is published."""
    result = _run_image_wrapper(sandbox, THEIA_STUB_RC="1")
    assert result.returncode != 0
    assert "cbom-image" in result.stderr
    assert not (sandbox / "reports" / "cbom.image.cdx.json").read_text(
        encoding="utf-8"
    ).strip()


# --- merge preparation ---------------------------------------------------------

# A valid merged document looks exactly like its inputs: the merge pass's
# output check in the wrapper needs a non-empty, CycloneDX 1.6 document.


def _prep_root(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "reports").mkdir(parents=True)
    (root / "reports" / "cbom.repo.cdx.json").write_text(_REPO_CBOM, encoding="utf-8")
    (root / "reports" / "cbom.image.cdx.json").write_text(_THEIA_DOC, encoding="utf-8")
    return root


def test_prepare_cbom_writes_the_contract_and_the_merged_document(
    tmp_path: Path,
) -> None:
    """The contract carries the complete validation argv (design D5): the
    execution job holds no tool flags of its own. The preparation itself
    writes the merged document — the component union of both inputs
    (measured on the first real run: cyclonedx-cli 0.33.1 merge injects
    `"state": "null"` strings into relatedCryptoMaterialProperties and
    produces schema-invalid documents from valid inputs, with no upstream
    fix — so the merge is gate logic in stdlib Python)."""
    root = _prep_root(tmp_path)
    contract = tmp_path / "supply-chain-cbom.env"
    values = supply_chain.prepare_cbom(root, {}, contract)
    text = contract.read_text(encoding="utf-8")
    assert text == (
        "CBOM_VALIDATE_ARGS=--input-file reports/cbom.cdx.json"
        " --input-version v1_6 --fail-on-errors\n"
    )
    assert values["CBOM_VALIDATE_ARGS"].endswith("--fail-on-errors")


def test_prepare_cbom_merges_the_component_union_of_both_documents(
    tmp_path: Path,
) -> None:
    """The merged document preserves the cryptographic assets of both
    inputs: the union of the two component sets, deduplicated by identity
    (bom-ref, else name@version), with the repository document's metadata
    — its subject is the project. It declares CycloneDX 1.6."""
    root = _prep_root(tmp_path)
    repo = json.loads(_REPO_CBOM)
    image = json.loads(_THEIA_DOC)
    shared_ref = "pkg:npm/shared@1.0.0"
    repo["components"] = [
        {"type": "library", "name": "repo-only", "bom-ref": "pkg:npm/repo-only@1.0.0"},
        {"type": "library", "name": "shared", "version": "1.0.0", "bom-ref": shared_ref},
    ]
    image["components"] = [
        {"type": "cryptographic-asset", "name": "image-only", "bom-ref": "pkg:npm/image-only@1.0.0"},
        # The same component as the repo document's: one copy in the union.
        {"type": "library", "name": "shared", "version": "1.0.0", "bom-ref": shared_ref},
    ]
    (root / "reports" / "cbom.repo.cdx.json").write_text(
        json.dumps(repo), encoding="utf-8"
    )
    (root / "reports" / "cbom.image.cdx.json").write_text(
        json.dumps(image), encoding="utf-8"
    )
    supply_chain.prepare_cbom(root, {}, tmp_path / "supply-chain-cbom.env")
    merged = json.loads((root / "reports" / "cbom.cdx.json").read_text(encoding="utf-8"))
    assert merged["bomFormat"] == "CycloneDX"
    assert merged["specVersion"] == "1.6"
    refs = [c["bom-ref"] for c in merged["components"]]
    assert refs == ["pkg:npm/repo-only@1.0.0", shared_ref, "pkg:npm/image-only@1.0.0"]
    assert merged["metadata"]["component"] == repo["metadata"]["component"]


def test_prepare_cbom_merges_components_without_a_bom_ref_by_name(
    tmp_path: Path,
) -> None:
    root = _prep_root(tmp_path)
    repo = json.loads(_REPO_CBOM)
    image = json.loads(_THEIA_DOC)
    repo["components"] = [{"type": "library", "name": "alpha", "version": "2.0"}]
    image["components"] = [
        {"type": "library", "name": "alpha", "version": "2.0"},
        {"type": "library", "name": "alpha", "version": "3.0"},
    ]
    (root / "reports" / "cbom.repo.cdx.json").write_text(
        json.dumps(repo), encoding="utf-8"
    )
    (root / "reports" / "cbom.image.cdx.json").write_text(
        json.dumps(image), encoding="utf-8"
    )
    supply_chain.prepare_cbom(root, {}, tmp_path / "supply-chain-cbom.env")
    merged = json.loads((root / "reports" / "cbom.cdx.json").read_text(encoding="utf-8"))
    assert sorted((c["name"], c["version"]) for c in merged["components"]) == [
        ("alpha", "2.0"),
        ("alpha", "3.0"),
    ]


_BAD_CBOM_SAMPLES = {
    "missing": None,
    "empty": "",
    "whitespace": "   \n",
    "not-json": "not json at all\n",
    "not-cyclonedx": '{"bomFormat": "SPDX", "specVersion": "1.6"}\n',
    "not-1-6": '{"bomFormat": "CycloneDX", "specVersion": "1.5"}\n',
}


@pytest.mark.parametrize(
    "sample", sorted(_BAD_CBOM_SAMPLES), ids=lambda s: s
)
@pytest.mark.parametrize("document", ["cbom.repo.cdx.json", "cbom.image.cdx.json"])
def test_prepare_cbom_fails_closed_naming_the_bad_document(
    tmp_path: Path, document: str, sample: str
) -> None:
    """The bad samples: a missing, empty, non-JSON, non-CycloneDX, or
    non-1.6 document fails the preparation closed, naming it, and no
    contract is written — the merge job never runs without one."""
    root = _prep_root(tmp_path)
    content = _BAD_CBOM_SAMPLES[sample]
    path = root / "reports" / document
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding="utf-8")
    contract = tmp_path / "supply-chain-cbom.env"
    with pytest.raises(ContractError) as raised:
        supply_chain.prepare_cbom(root, {}, contract)
    assert document in str(raised.value)
    assert not contract.exists()
    # Fail-closed before anything is written: no merged document either.
    assert not (root / "reports" / "cbom.cdx.json").exists()


# --- merge pass ----------------------------------------------------------------

_MERGED_CBOM = (
    '{"bomFormat": "CycloneDX", "specVersion": "1.6",'
    ' "metadata": {"component": {"name": "demo-pipeline"}},'
    ' "components": [{"name": "rsa-2048-key", "type": "cryptographic-asset"},'
    ' {"name": "theia-cert", "type": "cryptographic-asset"}]}\n'
)


def _merge_env(sandbox: Path, **extra: str) -> dict[str, str]:
    """The merge wrapper's environment, with the contract the preparation
    wrote for the sandbox's fixture document pair."""
    root = sandbox
    reports = root / "reports"
    reports.mkdir(exist_ok=True)
    (root / "reports" / "cbom.repo.cdx.json").write_text(_REPO_CBOM, encoding="utf-8")
    (root / "reports" / "cbom.image.cdx.json").write_text(_THEIA_DOC, encoding="utf-8")
    env = _gate_env(sandbox, STUB_LOG=str(sandbox / "cyclonedx.log"))
    env.update(
        supply_chain.prepare_cbom(
            root, {}, root / "reports" / "supply-chain-cbom.env"
        )
    )
    env.update(extra)
    return env


def _run_merge_wrapper(
    sandbox: Path, **env_extra: str
) -> subprocess.CompletedProcess[str]:
    env = _merge_env(sandbox)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-cbom-merge.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _cycli_argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "cyclonedx.log").read_text(encoding="utf-8").splitlines()


def test_merge_wrapper_runs_exactly_the_contract_argv(sandbox: Path) -> None:
    """The tool receives exactly the contract's argv: no wrapper defaults,
    no flags in the YAML — the preparation is the only source of arguments.
    The wrapper validates the merged document the preparation wrote; it
    never invokes the merge itself."""
    result = _run_merge_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    contract = supply_chain.prepare_cbom(
        sandbox, {}, sandbox / "reports" / "supply-chain-cbom.env"
    )
    assert _cycli_argv_log(sandbox) == [
        f"validate {contract['CBOM_VALIDATE_ARGS']}",
    ]
    assert not any(line.startswith("merge") for line in _cycli_argv_log(sandbox))


def test_merge_wrapper_fails_on_a_failed_validation(sandbox: Path) -> None:
    """The deliberate bad sample: the validate exit code is the schema
    verdict — a non-zero exit fails the job."""
    result = _run_merge_wrapper(sandbox, CYCLI_STUB_VALIDATE_RC="1")
    assert result.returncode != 0
    assert "schema verdict" in result.stderr


def test_merge_wrapper_fails_closed_when_no_merged_document_is_present(
    sandbox: Path,
) -> None:
    """The bad sample: the validated document never arrived (an upstream
    job published nothing) — the wrapper fails closed naming the missing
    document."""
    env = _merge_env(sandbox)
    (sandbox / "reports" / "cbom.cdx.json").unlink()
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-cbom-merge.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "cbom.cdx.json" in result.stderr


def test_merge_wrapper_fails_closed_on_an_empty_merged_document(
    sandbox: Path,
) -> None:
    env = _merge_env(sandbox)
    (sandbox / "reports" / "cbom.cdx.json").write_text("   \n", encoding="utf-8")
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-cbom-merge.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "cbom.cdx.json" in result.stderr


def test_merge_wrapper_fails_closed_without_the_contract(sandbox: Path) -> None:
    """The contract is the only source of argv: a missing value fails
    closed naming it, before any tool runs."""
    env = _gate_env(sandbox, STUB_LOG=str(sandbox / "cyclonedx.log"))
    env["CBOM_VALIDATE_ARGS"] = ""
    env["CBOM_MERGE_ARGS"] = ""
    result = subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-cbom-merge.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "CBOM_VALIDATE_ARGS" in result.stderr
    assert not (sandbox / "cyclonedx.log").exists()
