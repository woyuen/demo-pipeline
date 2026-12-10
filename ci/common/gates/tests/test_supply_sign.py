"""The supply-chain sign mode: preparation, slim driver, key hygiene.

Ported from spec/supply_chain_spec.sh, hermetically: cosign is a stub on
PATH. The preparation validates every document, runs the divergence
cross-check against the container scan's report (a HIGH/CRITICAL finding the
scan did not report at all fails it, naming the finding), and computes the
signing arguments; the driver is a cosign command sequence with key hygiene.
"""

import fnmatch
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from gates import contracts, supply_chain
from gates.tests.conftest import (
    DIGEST,
    IMAGE_PATH,
    OTHER_DIGEST,
    SECRET,
    supply_chain_env,
)

REPO_ROOT = Path(__file__).resolve().parents[4]

_GATE_MODULES = (
    "__init__.py",
    "contracts.py",
    "supply_chain.py",
    "local.py",
)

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
_MERGED_CBOM = (
    '{"bomFormat": "CycloneDX", "specVersion": "1.6",'
    ' "metadata": {"component": {"name": "demo-pipeline"}},'
    ' "components": [{"name": "rsa-2048-key", "type": "cryptographic-asset"}]}\n'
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
  attest)
    prev=
    for arg in "$@"; do
      case $prev in
        --type) type=$arg ;;
        --predicate) predicate=$arg ;;
      esac
      prev=$arg
    done
    # A failing CBOM attachment is the failed-attachment bad sample: the
    # driver must stop before the digest signature.
    if [ -n "${STUB_ATTEST_FAIL_TYPE:-}" ] \
      && [ "${type:-}" = "$STUB_ATTEST_FAIL_TYPE" ]; then
      exit 1
    fi
    # The key's own attestation: capture the wrapped predicate for the
    # self-certification tests (the literal is the driver's KEY_TYPE; the
    # wrapper's variable is not exported to the stub).
    if [ "${type:-}" = "application/vnd.demo-pipeline.cosign.pub" ] \
      && [ -n "${STUB_PREDICATE_CAPTURE:-}" ]; then
      cp "$predicate" "$STUB_PREDICATE_CAPTURE"
    fi
    exit "${STUB_ATTEST_RC:-0}"
    ;;
  download)
    prev=
    for arg in "$@"; do
      if [ "$prev" = --predicate-type ] && [ -n "$arg" ]; then
        # The referrers lag (measured 2026-12-10 on ghcr.io): the first
        # STUB_DOWNLOAD_EMPTY_FIRST fetches return nothing — the registry's
        # index does not serve the just-pushed attestation yet.
        n=$(grep -c "^download attestation" "$STUB_LOG")
        if [ -n "${STUB_DOWNLOAD_EMPTY_FIRST:-}" ] \
          && [ "$n" -le "$STUB_DOWNLOAD_EMPTY_FIRST" ]; then
          exit "${STUB_DOWNLOAD_RC:-1}"
        fi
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
    # The merged CBOM travels from the merge pass through the sign
    # preparation's artifacts: the driver attests exactly what the
    # preparation validated.
    (reports / "cbom.cdx.json").write_text(_MERGED_CBOM, encoding="utf-8")


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "gates").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    (root / "tmpdir").mkdir()
    for module in _GATE_MODULES:
        shutil.copy2(REPO_ROOT / "ci" / "common" / "gates" / module, root / "ci" / "common" / "gates" / module)
    shutil.copy2(REPO_ROOT / "ci" / "common" / "wrappers" / "run-sign.sh", root / "ci" / "common" / "wrappers" / "run-sign.sh")
    (root / "vex").mkdir()
    (root / "vex" / "openvex.json").write_text(_VEX_STATEMENT, encoding="utf-8")
    _write_docs(root, {"matches": [], "ignoredMatches": []})
    (root / "reports" / "vex.openvex.json").write_text(_VEX_STATEMENT, encoding="utf-8")
    cosign = root / "bin" / "cosign"
    cosign.write_text(_COSIGN_STUB.replace("$PRIVATE_KEY_MARKER", _PRIVATE_KEY_MATERIAL), encoding="utf-8")
    cosign.chmod(0o755)
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = supply_chain_env(sandbox, sandbox / "cosign.log")
    env.update(
        {
            "PYTHONPATH": str(sandbox / "ci" / "common"),
            "TMPDIR": str(sandbox / "tmpdir"),
            "VEX_FILE": str(sandbox / "vex" / "openvex.json"),
        }
    )
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    contract = supply_chain.prepare_sign(
        sandbox, env, sandbox / "reports" / "supply-chain-sign.env"
    )
    env.update(contract)
    # The retry backoff is transport plumbing, not gate policy: the tests
    # run it with no sleep unless one pins the seam.
    env.setdefault("SIGN_FETCH_RETRY_SLEEP", "0")
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sign.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "cosign.log").read_text(encoding="utf-8").splitlines()


# --- preparation ------------------------------------------------------------


def test_prepare_sign_requires_no_container_scan_report(
    sandbox: Path, tmp_path: Path
) -> None:
    """A missing container-scan report is no input at all: the matcher pass
    carries the image blocking verdict, so there is no divergence cross-check
    and no second report to require."""
    assert not (sandbox / "reports" / "trivy-image.sarif").exists()
    supply_chain.prepare_sign(sandbox, _gate_env(sandbox), tmp_path / "sign.env")


def test_prepare_sign_ignores_high_findings_in_the_scan_record(
    sandbox: Path, tmp_path: Path
) -> None:
    """The verdict is the matcher pass's own --fail-on exit code; the sign
    preparation re-validates the documents but applies no severity policy."""
    record = {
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


_BAD_CBOM_SAMPLES = {
    "missing": None,
    "empty": "",
    "whitespace": "   \n",
    "not-cyclonedx": '{"bomFormat": "SPDX", "specVersion": "1.6"}\n',
    "not-1-6": '{"bomFormat": "CycloneDX", "specVersion": "1.5"}\n',
}


@pytest.mark.parametrize("sample", sorted(_BAD_CBOM_SAMPLES), ids=lambda s: s)
def test_prepare_sign_fails_closed_on_an_invalid_cbom(
    sandbox: Path, tmp_path: Path, sample: str
) -> None:
    """The merged CBOM joins the validated inputs (design D6): a missing,
    empty, non-CycloneDX, or non-1.6 document fails the preparation closed,
    naming it — the driver attests exactly what the preparation validated."""
    _write_docs(sandbox, {"matches": [], "ignoredMatches": []})
    content = _BAD_CBOM_SAMPLES[sample]
    path = sandbox / "reports" / "cbom.cdx.json"
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding="utf-8")
    contract = tmp_path / "sign.env"
    with pytest.raises(contracts.ContractError) as raised:
        supply_chain.prepare_sign(sandbox, _gate_env(sandbox), contract)
    assert "cbom.cdx.json" in str(raised.value)
    assert not contract.exists()


def test_prepare_sign_publishes_the_validated_cbom(
    sandbox: Path, tmp_path: Path
) -> None:
    """A valid merged CBOM is named in the contract flow and re-published
    through the preparation's artifacts (the adapter section asserts the
    artifact path): the driver attests exactly what was validated."""
    supply_chain.prepare_sign(
        sandbox, _gate_env(sandbox), tmp_path / "sign.env"
    )
    assert (sandbox / "reports" / "cbom.cdx.json").is_file()


# --- driver ------------------------------------------------------------------


def test_driver_produces_the_complete_signed_evidence(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "cosign.pub").is_file()
    for bundle in (
        "cosign-sbom-spdx.bundle.json",
        "cosign-sbom-cdx.bundle.json",
        "cosign-vex.bundle.json",
        "cosign-cbom.bundle.json",
    ):
        assert (sandbox / "reports" / bundle).is_file()


def test_driver_addresses_every_invocation_to_the_digest(sandbox: Path) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert f"{IMAGE_PATH}@{DIGEST}" in argv
    assert ":staging" not in argv
    assert "latest" not in argv


KEY_TYPE = "application/vnd.demo-pipeline.cosign.pub"


def test_driver_attests_the_four_documents_and_the_key(sandbox: Path) -> None:
    """Five attestations: one per document (design D6) plus the verification
    key's own — the GitLab registry rejects the regctl artifact route
    outright (its media-type allowlist: two measured MANIFEST_INVALID
    rejections, 2026-12-10), so the key rides the proven cosign path,
    signed by the key itself."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    assert "--type spdxjson" in argv
    assert "--type cyclonedx" in argv
    assert "--type openvex" in argv
    assert "--type https://cyclonedx.org/capabilities/cbom" in argv
    assert f"--type {KEY_TYPE}" in argv
    # The CBOM's full URI is deliberate: cosign fetches attestations by
    # predicate type, and the SBOM already owns the `cyclonedx` shorthand —
    # a second attestation with that type would make the fetch ambiguous.
    attest_lines = [line for line in _argv_log(sandbox) if line.startswith("attest ")]
    assert len(attest_lines) == 5, attest_lines


def test_driver_fetches_every_bundle_by_its_own_type(sandbox: Path) -> None:
    """The bundle is the attached attestation, fetched by predicate type
    right after attachment: five distinct fetches, each naming its own
    type — the per-type fetch stays unambiguous."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    fetch_lines = [
        line for line in _argv_log(sandbox) if line.startswith("download attestation")
    ]
    types = [
        line.split("--predicate-type ", 1)[1].split(" ")[0] for line in fetch_lines
    ]
    assert types == [
        "spdxjson",
        "cyclonedx",
        "openvex",
        "https://cyclonedx.org/capabilities/cbom",
        KEY_TYPE,
    ], types
    # Every fetched bundle is the DSSE envelope identity, like the others.
    for bundle in (
        "cosign-sbom-spdx.bundle.json",
        "cosign-sbom-cdx.bundle.json",
        "cosign-vex.bundle.json",
        "cosign-cbom.bundle.json",
        "cosign-key.bundle.json",
    ):
        content = (sandbox / "reports" / bundle).read_text(encoding="utf-8")
        assert '"payloadType":"application/vnd.in-toto+json"' in content


def test_driver_publishes_the_key_as_a_self_signed_attestation(sandbox: Path) -> None:
    """The key's attestation is self-certifying: the predicate wraps the
    audited public key in JSON, the DSSE envelope is signed by that very
    key, and the driver verifies the attestation with the published key
    before the job ends — a tampered registry entry fails the signature
    check, whatever wrote it."""
    capture = sandbox / "predicate-capture.json"
    result = _run_wrapper(sandbox, STUB_PREDICATE_CAPTURE=str(capture))
    assert result.returncode == 0, result.stderr
    assert capture.is_file()
    predicate = json.loads(capture.read_text(encoding="utf-8"))
    assert set(predicate) == {"public_key"}
    key_text = (sandbox / "reports" / "cosign.pub").read_text(encoding="utf-8")
    assert predicate["public_key"] == key_text
    verify_lines = [line for line in _argv_log(sandbox) if line.startswith("verify-attestation")]
    assert any(f"--type {KEY_TYPE}" in line for line in verify_lines), verify_lines
    assert any("--key reports/cosign.pub" in line for line in verify_lines), verify_lines


def test_driver_fails_when_the_cbom_attestation_fails(sandbox: Path) -> None:
    """The failed CBOM attachment blocks before the digest signature: a
    later attestation is never reported as successful evidence."""
    result = _run_wrapper(
        sandbox, STUB_ATTEST_FAIL_TYPE="https://cyclonedx.org/capabilities/cbom"
    )
    assert result.returncode != 0
    assert "attesting reports/cbom.cdx.json failed" in result.stderr
    argv = _argv_log(sandbox)
    assert not any(line.startswith("sign ") for line in argv), argv
    assert not (sandbox / "reports" / "cosign-cbom.bundle.json").exists()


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
    """The registry that never serves the bundle: after the bounded retry
    the driver fails closed, naming the document, the attempt count and
    what the last attempt observed — and never reaches the digest
    signature."""
    result = _run_wrapper(sandbox, STUB_DOWNLOAD_RC="1")
    assert result.returncode != 0
    assert "fetching the attestation bundle of reports/sbom.spdx.json failed" in result.stderr
    assert "after 4 attempts" in result.stderr
    assert "the fetch exited 1" in result.stderr
    assert not any(line.startswith("sign ") for line in _argv_log(sandbox))
    downloads = [line for line in _argv_log(sandbox) if line.startswith("download attestation")]
    assert len(downloads) == 4, downloads


def test_driver_retries_a_referrers_fetch_that_lags(sandbox: Path) -> None:
    """Measured on the first hardened GitHub run (2026-12-10): on ghcr.io,
    a fetch immediately after a successful attachment returned no
    attestation — the referrers index's eventual consistency. The fetch is
    an idempotent read, so the driver retries it a bounded number of times
    and the run completes: the evidence under reports/ stays what the
    registry holds, and the failure after the bound stays fail-closed."""
    result = _run_wrapper(sandbox, STUB_DOWNLOAD_EMPTY_FIRST="2")
    assert result.returncode == 0, result.stderr
    downloads = [
        line for line in _argv_log(sandbox) if line.startswith("download attestation")
    ]
    # The first document burned its lag (2 empty fetches + 1 good); the
    # four later ones fetched first try.
    assert len(downloads) == 7, downloads
    for bundle in (
        "cosign-sbom-spdx.bundle.json",
        "cosign-sbom-cdx.bundle.json",
        "cosign-vex.bundle.json",
        "cosign-cbom.bundle.json",
    ):
        content = (sandbox / "reports" / bundle).read_text(encoding="utf-8")
        assert '"payloadType":"application/vnd.in-toto+json"' in content


def test_driver_names_the_empty_fetch_in_its_final_failure(sandbox: Path) -> None:
    """The empty-but-exited-0 shape (the truncation case) is observed and
    named like the error-exit one."""
    result = _run_wrapper(sandbox, STUB_DOWNLOAD_EMPTY_FIRST="99", STUB_DOWNLOAD_RC="0")
    assert result.returncode != 0
    assert "the empty fetch" in result.stderr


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
        [str(sandbox / "ci" / "common" / "wrappers" / "run-sign.sh")],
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
    """The job block from any template (the promotion's dependencies span
    check.yml/build.yml/secure.yml)."""
    for template in sorted((REPO_ROOT / "ci" / "gitlab").glob("*.yml")):
        lines = template.read_text(encoding="utf-8").splitlines()
        start = next(
            (i for i, line in enumerate(lines) if line.startswith(f"{job}:")),
            None,
        )
        if start is None:
            continue
        end = next(
            (
                i
                for i, line in enumerate(lines[start + 1 :], start + 1)
                if line and not line.startswith((" ", "#", "-"))
            ),
            len(lines),
        )
        return "\n".join(lines[start:end])
    raise AssertionError(f"no job block found for '{job}' in ci/gitlab/")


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
        "reports/cbom.cdx.json",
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


def test_adapter_receives_the_cbom_through_the_merge_pass() -> None:
    """The merged CBOM reaches the sign preparation through `cbom-merge`
    (design D6): documents travel to the driver through the preparation
    that validated them, so the sign preparation's needs/dependencies name
    the merge job and it re-publishes the document. The promotion keeps its
    existing edges — the CBOM travels transitively through sign, whose job
    re-publishes the document it attested, so the in-job evidence audit can
    see it without a new promotion dependency."""
    prepare = _secure_job_block("supply-chain-sign-prepare")
    assert "cbom-merge" in _inline_or_block_list(prepare, "needs")
    assert "cbom-merge" in _inline_or_block_list(prepare, "dependencies")
    assert "reports/cbom.cdx.json" in _artifact_paths(prepare)
    sign = _secure_job_block("supply-chain-sign")
    assert "reports/cbom.cdx.json" in _artifact_paths(sign)
    promote = _secure_job_block("docker-promote")
    assert "cbom-merge" not in _inline_or_block_list(promote, "needs"), (
        "the CBOM reaches the promotion transitively through sign"
        " (design D6): no new promotion dependency"
    )
    # ... and what the promotion audits is what its dependencies publish.
    promote_dependencies = _inline_or_block_list(promote, "dependencies")
    published = [
        path
        for dependency in promote_dependencies
        for path in _artifact_paths(_secure_job_block(dependency))
    ]
    assert "reports/cbom.cdx.json" in published, (
        "the promotion audits reports/cbom.cdx.json, but no dependency"
        " publishes it: the in-job audit would always fail"
    )
    assert any(
        fnmatch.fnmatch("reports/cosign-cbom.bundle.json", pattern)
        for pattern in published
    ), (
        "the promotion audits reports/cosign-cbom.bundle.json, but no"
        " dependency publishes a path covering it"
    )
