"""The supply-chain sign mode: preparation, slim driver, key hygiene.

Ported from spec/supply_chain_spec.sh, hermetically: cosign is a stub on
PATH. The preparation validates every document, runs the divergence
cross-check against the container scan's report (a HIGH/CRITICAL finding the
scan did not report at all fails it, naming the finding), and computes the
signing arguments; the driver is a cosign command sequence with key hygiene.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from gates import contracts, supply_chain

REPO_ROOT = Path(__file__).resolve().parents[2]

_GATE_MODULES = (
    "__init__.py",
    "contracts.py",
    "supply_chain.py",
    "local.py",
)

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
OTHER_DIGEST = "sha256:" + "b" * 64
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

_PRIVATE_KEY_MATERIAL = "-----BEGIN ENCRYPTED COSIGN PRIVATE KEY-----"

_SPDX_DOC = (
    '{"spdxVersion": "SPDX-2.3", "comment": "' + DIGEST + '", "packages":'
    ' [{"externalRefs": [{"referenceLocator": "pkg:oci/debian@sha256:c0ffee"},'
    ' {"referenceLocator": "pkg:npm/express@4.18.2"}]}]}\n'
)
_CDX_DOC = (
    '{"bomFormat": "CycloneDX", "specVersion": "1.5", "metadata":'
    ' {"component": {"purl": "pkg:oci/debian@sha256:c0ffee"},'
    ' "properties": [{"name": "digest", "value": "' + DIGEST + '"}]},'
    ' "components": [{"purl": "pkg:npm/express@4.18.2"}]}\n'
)
_CATALOGUE = (
    '{"descriptor": {"name": "syft"}, "source": {"id": "' + DIGEST + '"},'
    ' "artifactRelationships": []}\n'
)
_VEX_STATEMENT = (
    '{\n  "@context": "https://openvex.dev/ns/v0.2.0",\n'
    '  "statements": [{"vulnerability": {"name": "CVE-2099-0001"},'
    ' "status": "not_affected", "timestamp": "2026-01-01T00:00:00Z"}]\n}\n'
)

_COSIGN_STUB = """\
#!/bin/sh
# Stub cosign: records every invocation, fakes the key pair and the
# attestation download, returns controllable verdicts.
: "${STUB_LOG:?STUB_LOG must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
case ${1:-} in
  login)
    stdin_bytes=$(wc -c | tr -d '[:space:]')
    printf 'login stdin bytes: %s\\n' "$stdin_bytes" >>"$STUB_LOG"
    exit "${STUB_LOGIN_RC:-0}"
    ;;
  generate-key-pair)
    prev=
    for arg in "$@"; do
      if [ "$prev" = --output-key-prefix ] && [ -n "$arg" ]; then
        printf 'PUBLIC KEY\\n' >"$arg.pub"
        printf '%s\\n' "$PRIVATE_KEY_MARKER" >"$arg.key"
      fi
      prev=$arg
    done
    exit "${STUB_KEYGEN_RC:-0}"
    ;;
  attest) exit "${STUB_ATTEST_RC:-0}" ;;
  download)
    prev=
    for arg in "$@"; do
      if [ "$prev" = --predicate-type ] && [ -n "$arg" ]; then
        printf '{"payloadType":"application/vnd.in-toto+json"}\\n'
      fi
      prev=$arg
    done
    exit "${STUB_DOWNLOAD_RC:-0}"
    ;;
  sign) exit "${STUB_SIGN_RC:-0}" ;;
  verify|verify-attestation)
    printf 'verification transcript: payload dump\\n'
    exit "${STUB_VERIFY_RC:-0}"
    ;;
esac
exit 0
"""


def _write_docs(root: Path, grype_record: dict) -> None:
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "sbom.spdx.json").write_text(_SPDX_DOC, encoding="utf-8")
    (reports / "sbom.cdx.json").write_text(_CDX_DOC, encoding="utf-8")
    (reports / "sbom.syft.json").write_text(_CATALOGUE, encoding="utf-8")
    record = {"source": {"target": {"digest": DIGEST}}, **grype_record}
    (reports / "grype.json").write_text(json.dumps(record), encoding="utf-8")
    (reports / "grype.cdx.json").write_text('{"bomFormat": "CycloneDX"}\n', encoding="utf-8")
    (reports / "grype.sarif").write_text('{"version": "2.1.0"}\n', encoding="utf-8")
    (reports / "trivy-image.sarif").write_text(
        '{"runs": [{"results": [{"ruleId": "CVE-2099-0001"}]}]}\n',
        encoding="utf-8",
    )


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "gates").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "tmpdir").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "gates" / module, root / "ci" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "run-sign.sh", root / "ci" / "run-sign.sh")
    (root / "vex").mkdir()
    (root / "vex" / "openvex.json").write_text(_VEX_STATEMENT, encoding="utf-8")
    _write_docs(root, {"matches": [], "ignoredMatches": []})
    (root / "reports" / "vex.openvex.json").write_text(_VEX_STATEMENT, encoding="utf-8")
    cosign = root / "bin" / "cosign"
    cosign.write_text(_COSIGN_STUB.replace("$PRIVATE_KEY_MARKER", _PRIVATE_KEY_MATERIAL), encoding="utf-8")
    cosign.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "PYTHONPATH": str(sandbox / "ci"),
        "STUB_LOG": str(sandbox / "cosign.log"),
        "TMPDIR": str(sandbox / "tmpdir"),
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
        "VEX_FILE": str(sandbox / "vex" / "openvex.json"),
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    contract = supply_chain.prepare_sign(
        sandbox, env, sandbox / "reports" / "supply-chain-sign.env"
    )
    env.update(contract)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "run-sign.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "cosign.log").read_text(encoding="utf-8").splitlines()


# --- preparation: divergence cross-check ------------------------------------


def _divergent_record() -> dict:
    return {
        "matches": [
            {
                "vulnerability": {
                    "id": "CVE-2099-1234",
                    "severity": "High",
                    "relatedVulnerabilities": [{"id": "GHSA-abcdefgh"}],
                }
            }
        ],
        "ignoredMatches": [],
    }


def test_prepare_sign_fails_naming_a_finding_the_scan_did_not_report(
    sandbox: Path, tmp_path: Path
) -> None:
    _write_docs(sandbox, _divergent_record())
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")
    assert "CVE-2099-1234" in str(raised.value)
    assert not (tmp_path / "sign.env").exists()


def test_prepare_sign_reconciles_identifiers_across_aliases(
    sandbox: Path, tmp_path: Path
) -> None:
    record = _divergent_record()
    record["matches"][0]["vulnerability"]["relatedVulnerabilities"] = [
        {"id": "CVE-2099-0001"}
    ]
    _write_docs(sandbox, record)
    supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")


def test_prepare_sign_does_not_count_a_vex_suppressed_finding(
    sandbox: Path, tmp_path: Path
) -> None:
    record = {
        "matches": [],
        "ignoredMatches": [
            {"vulnerability": {"id": "CVE-2099-1234", "severity": "Critical"}}
        ],
    }
    _write_docs(sandbox, record)
    supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")


def test_prepare_sign_does_not_regate_other_severities(
    sandbox: Path, tmp_path: Path
) -> None:
    record = {
        "matches": [
            {"vulnerability": {"id": "CVE-2099-1234", "severity": "Medium"}}
        ],
        "ignoredMatches": [],
    }
    _write_docs(sandbox, record)
    supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")


def test_prepare_sign_rejects_a_tampered_document(
    sandbox: Path, tmp_path: Path
) -> None:
    _write_docs(sandbox, {"matches": [], "ignoredMatches": []})
    doc = sandbox / "reports" / "sbom.spdx.json"
    doc.write_text(_SPDX_DOC.replace(DIGEST, OTHER_DIGEST), encoding="utf-8")
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")
    # The fail-closed message names the document and the digest it must carry.
    assert "sbom.spdx.json" in str(raised.value)
    assert DIGEST in str(raised.value)
    assert not (tmp_path / "sign.env").exists()


def test_prepare_sign_rejects_a_foreign_cdx_component(
    sandbox: Path, tmp_path: Path
) -> None:
    _write_docs(sandbox, {"matches": [], "ignoredMatches": []})
    cdx = sandbox / "reports" / "sbom.cdx.json"
    cdx.write_text(
        _CDX_DOC.replace('"pkg:npm/express@4.18.2"', '"pkg:npm/foreign@9.9.9"'),
        encoding="utf-8",
    )
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")
    assert "foreign@9.9.9" in str(raised.value)


def test_prepare_sign_rejects_statementless_vex(
    sandbox: Path, tmp_path: Path
) -> None:
    _write_docs(sandbox, {"matches": [], "ignoredMatches": []})
    (sandbox / "vex" / "openvex.json").write_text(
        '{"@context": "https://openvex.dev/ns/v0.2.0", "statements": []}\n',
        encoding="utf-8",
    )
    (sandbox / "reports" / "vex.openvex.json").write_text(
        '{"@context": "https://openvex.dev/ns/v0.2.0", "statements": []}\n',
        encoding="utf-8",
    )
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")
    assert "no statements" in str(raised.value)


def test_prepare_sign_rejects_a_published_vex_differing_from_the_committed(
    sandbox: Path, tmp_path: Path
) -> None:
    _write_docs(sandbox, {"matches": [], "ignoredMatches": []})
    (sandbox / "reports" / "vex.openvex.json").write_text(
        _VEX_STATEMENT.replace("not_affected", "affected"), encoding="utf-8"
    )
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")
    assert "does not match the committed" in str(raised.value)


# --- driver ------------------------------------------------------------------


def test_driver_produces_the_complete_signed_evidence(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "cosign.pub").is_file()
    for bundle in (
        "cosign-sbom-spdx.bundle.json",
        "cosign-sbom-cdx.bundle.json",
        "cosign-vex.bundle.json",
    ):
        assert (sandbox / "reports" / bundle).is_file()


def test_driver_addresses_every_invocation_to_the_digest(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert f"{IMAGE_PATH}@{DIGEST}" in argv
    assert ":staging" not in argv
    assert "latest" not in argv


def test_driver_attests_the_three_documents(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert "--type spdxjson" in argv
    assert "--type cyclonedx" in argv
    assert "--type openvex" in argv


def test_driver_logs_in_with_the_password_on_standard_input_only(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    login_lines = [line for line in _argv_log(sandbox) if "login" in line]
    assert any("login stdin bytes:" in line for line in login_lines)
    assert all(SECRET not in line for line in _argv_log(sandbox))


def test_driver_keeps_the_verification_transcript_out_of_the_job_log(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert "payload dump" not in result.stdout


def test_driver_verifies_offline_with_the_published_key(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert "--insecure-ignore-tlog" in argv
    assert "--key reports/cosign.pub" in argv


def test_driver_fails_on_a_tampered_digest_verification(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_VERIFY_RC="1")
    assert result.returncode != 0
    assert "verifying" in result.stderr


def test_driver_fails_when_key_generation_fails(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_KEYGEN_RC="1")
    assert result.returncode != 0
    assert not (sandbox / "reports" / "cosign.pub").exists()


def test_driver_fails_when_an_attestation_fails_and_attests_nothing_later(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_ATTEST_RC="1")
    assert result.returncode != 0
    argv = _argv_log(sandbox)
    attest_count = sum(1 for line in argv if " attest" in f" {line}")
    assert attest_count == 1


def test_driver_fails_when_a_bundle_cannot_be_fetched(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_DOWNLOAD_RC="1")
    assert result.returncode != 0
    assert "fetching the attestation bundle" in result.stderr


def test_driver_fails_when_signing_fails(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_SIGN_RC="1")
    assert result.returncode != 0


def test_driver_needs_cosign_on_path(sandbox: Path) -> None:
    env = _gate_env(sandbox)
    contract = supply_chain.prepare_sign(
        sandbox, env, sandbox / "reports" / "supply-chain-sign.env"
    )
    env.update(contract)
    env["PATH"] = "/usr/bin:/bin"
    result = subprocess.run(
        [str(sandbox / "ci" / "run-sign.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "cosign" in result.stderr


def test_private_key_appears_in_no_log_or_artifact(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    # The generated private key material is never published, logged, or left
    # behind: the temporary directory the key lived in is gone. (The stub
    # script itself is not evidence and is excluded; every published report
    # and every log line is scanned.)
    assert SECRET not in result.stdout + result.stderr
    published = list((sandbox / "reports").rglob("*"))
    published.append(sandbox / "cosign.log")
    for path in published:
        if path.is_file():
            assert _PRIVATE_KEY_MATERIAL not in path.read_text(
                encoding="utf-8", errors="ignore"
            ), path
    assert list((sandbox / "tmpdir").iterdir()) == []


# --- adapter wiring ----------------------------------------------------------
# Every file the driver reads (the attestation predicates) must reach the
# execution job through its `dependencies` — a contract cannot carry files,
# and a missing predicate fails cosign at attest time (measured).


def _secure_job_block(job: str) -> str:
    text = (REPO_ROOT / "ci" / "templates" / "secure.yml").read_text(encoding="utf-8")
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"{job}:"))
    end = next(
        (
            i
            for i, line in enumerate(lines[start + 1 :], start + 1)
            if line and not line.startswith((" ", "#", "-"))
        ),
        len(lines),
    )
    return "\n".join(lines[start:end])


def _inline_or_block_list(block: str, key: str) -> list[str]:
    """The values of a YAML list that is either inline or block form."""
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith(f"{key}: [") and stripped.endswith("]"):
            inner = stripped[stripped.index("[") + 1 : -1]
            return [item.strip() for item in inner.split(",")]
    items: list[str] = []
    under_key = False
    for line in block.splitlines():
        stripped = line.strip()
        if stripped == f"{key}:":
            under_key = True
            continue
        if under_key:
            if stripped.startswith("- "):
                items.append(stripped[2:].strip())
            elif stripped:
                under_key = False
    return items


def _artifact_paths(block: str) -> list[str]:
    """The artifact path entries a job block publishes."""
    paths: list[str] = []
    under_paths = False
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith("paths:"):
            under_paths = True
            continue
        if under_paths:
            if stripped.startswith("- "):
                paths.append(stripped[2:].strip())
            elif stripped:
                under_paths = False
    return paths


@pytest.mark.parametrize(
    "predicate",
    [
        "reports/sbom.spdx.json",
        "reports/sbom.cdx.json",
        "reports/vex.openvex.json",
    ],
)
def test_adapter_delivers_every_attestation_predicate_to_the_sign_job(
    predicate: str,
) -> None:
    sign = _secure_job_block("supply-chain-sign")
    dependencies = _inline_or_block_list(sign, "dependencies")
    assert dependencies, "supply-chain-sign must declare its dependencies"
    published = [
        path
        for dependency in dependencies
        for path in _artifact_paths(_secure_job_block(dependency))
    ]
    assert predicate in published, (
        f"the sign driver attests {predicate}, but no dependency of"
        " supply-chain-sign publishes it: cosign fails at attest time"
    )
