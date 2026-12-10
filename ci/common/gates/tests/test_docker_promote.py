"""The image promotion gate: the merged execution wrapper (design D2, D5).

The trivial prepare → execution pair is merged: the wrapper audits the
complete evidence set in-job — before the copy — and guards the trivial
inputs it consumes fail-closed. Hermetically: regctl is a stub on PATH; no
network, no registry.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]

HEX64 = "a" * 64
DIGEST = f"sha256:{HEX64}"
OTHER_DIGEST = "sha256:" + "b" * 64
COMMIT = "c" * 40
SECRET = "sup3rs3cret-registry-password"
REGISTRY = "registry.test"
IMAGE_PATH = "registry.test/group/project"

# The complete evidence set the promotion audits, relative to the repository
# root — the report every gate publishes, even on failure. Kept beside the
# wrapper's list: the sync test below ties the two together.
EVIDENCE_REPORTS = (
    "reports/semgrep.sarif",
    "reports/kingfisher.sarif",
    "reports/grype-sca.sarif",
    "reports/trivy-iac.sarif",
    "reports/sbom.spdx.json",
    "reports/sbom.cdx.json",
    "reports/sbom.syft.json",
    "reports/grype.json",
    "reports/grype.cdx.json",
    "reports/grype.sarif",
    "reports/vex.openvex.json",
    "reports/cbom.cdx.json",
    "reports/cosign.pub",
    "reports/cosign-sbom-spdx.bundle.json",
    "reports/cosign-sbom-cdx.bundle.json",
    "reports/cosign-vex.bundle.json",
    "reports/cosign-cbom.bundle.json",
    "reports/image-digest.txt",
)

_REGCTL_STUB = """\
#!/bin/sh
# Stub regctl: records every invocation (and, for registry login, the byte
# count read from standard input — never the bytes) and returns controllable
# results. The subcommands are the wrapper's registry calls: registry login,
# image copy, manifest get, artifact put, artifact get (verified against
# regctl 0.12.0).
: "${STUB_LOG:?STUB_LOG must be set}"
: "${STUB_DIGEST_DEFAULT:?STUB_DIGEST_DEFAULT must be set}"
printf '%s\\n' "$*" >>"$STUB_LOG"
case "$1 $2" in
  "registry login")
    stdin_bytes=$(wc -c | tr -d '[:space:]')
    printf 'login stdin bytes: %s\\n' "$stdin_bytes" >>"$STUB_LOG"
    exit "${STUB_LOGIN_RC:-0}"
    ;;
  "image copy") exit "${STUB_COPY_RC:-0}" ;;
  "manifest get")
    if [ -n "${STUB_NO_DIGEST:-}" ]; then
      printf '\\n'
    else
      printf '%s\\n' "$STUB_DIGEST_DEFAULT"
    fi
    exit "${STUB_INSPECT_RC:-0}"
    ;;
  "artifact put") exit "${STUB_ARTIFACT_PUT_RC:-0}" ;;
  "artifact get")
    # The fetch-back serves the audited key (match), nothing (empty), or
    # other bytes (diff), per the test's control variable.
    case "${STUB_KEY_FETCH:-match}" in
      match) cat "${STUB_KEY_FILE:-reports/cosign.pub}" ;;
      empty) : ;;
      diff) printf 'not-the-signing-key\\n' ;;
    esac
    exit "${STUB_ARTIFACT_GET_RC:-0}"
    ;;
esac
exit 0
"""


@pytest.fixture
def sandbox(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "ci" / "common" / "tools").mkdir(parents=True)
    (root / "ci" / "common" / "wrappers").mkdir(parents=True)
    (root / "bin").mkdir()
    shutil.copy2(REPO_ROOT / "ci" / "common" / "tools" / "lib.sh",
        root / "ci" / "common" / "tools" / "lib.sh")
    shutil.copy2(
        REPO_ROOT / "ci" / "common" / "wrappers" / "run-docker-promote.sh", root / "ci" / "common" / "wrappers" / "run-docker-promote.sh"
    )
    regctl = root / "bin" / "regctl"
    regctl.write_text(_REGCTL_STUB, encoding="utf-8")
    regctl.chmod(0o755)
    # The complete evidence set, as the pipeline's evidence jobs publish it
    # (reports/ is where every gate writes).
    for report in EVIDENCE_REPORTS:
        path = root / report
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'{"evidence"}\n', encoding="utf-8")
    (root / "reports" / "image-digest.txt").write_text(f"{DIGEST}\n", encoding="utf-8")
    return root


def _gate_env(sandbox: Path, **extra: str) -> dict[str, str]:
    env = {
        "PATH": f"{sandbox / 'bin'}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "STUB_LOG": str(sandbox / "regctl.log"),
        "STUB_DIGEST_DEFAULT": DIGEST,
        "IMAGE_DIGEST": DIGEST,
        "CI_REGISTRY": REGISTRY,
        "CI_REGISTRY_IMAGE": IMAGE_PATH,
        "CI_REGISTRY_USER": "ci-user",
        "CI_REGISTRY_PASSWORD": SECRET,
        "CI_COMMIT_SHA": COMMIT,
    }
    env.update(extra)
    return env


def _run_wrapper(sandbox: Path, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = _gate_env(sandbox)
    env.update(env_extra)
    return subprocess.run(
        [str(sandbox / "ci" / "common" / "wrappers" / "run-docker-promote.sh")],
        env=env,
        cwd=sandbox,
        capture_output=True,
        text=True,
        check=False,
    )


def _argv_log(sandbox: Path) -> list[str]:
    return (sandbox / "regctl.log").read_text(encoding="utf-8").splitlines()


def test_the_wrapper_audits_every_report_the_test_list_holds(sandbox: Path) -> None:
    # The wrapper's audit list and the test's fixture list are the same set:
    # the wrapper must name every report the evidence jobs publish.
    wrapper = (sandbox / "ci" / "common" / "wrappers" / "run-docker-promote.sh").read_text(encoding="utf-8")
    for report in EVIDENCE_REPORTS:
        assert report in wrapper, report


def test_wrapper_disables_tls_when_the_local_entry_declares_it(sandbox: Path) -> None:
    """The local emulation's loopback registry is plain HTTP (the buildah
    insecure-registries conf's regctl twin, the local-emulation change's
    measured facts): the local entry passes CI_REGISTRY_TLS_DISABLED=true
    and the wrapper configures the endpoint before the login. The platform
    never sets the variable — its registries are HTTPS and stay default."""
    result = _run_wrapper(sandbox, CI_REGISTRY_TLS_DISABLED="true")
    assert result.returncode == 0, result.stderr
    assert f"registry set {REGISTRY} --tls disabled" in _argv_log(sandbox)[0], _argv_log(sandbox)


def test_wrapper_leaves_tls_default_without_the_declaration(sandbox: Path) -> None:
    """The platform shape: no TLS variable, no registry-set call — the
    wrapper's regctl behavior is exactly what the pipeline always ran."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert not any("registry set" in line for line in _argv_log(sandbox)), _argv_log(sandbox)


@pytest.mark.parametrize("report", EVIDENCE_REPORTS)
def test_wrapper_audits_the_evidence_set_before_any_copy(
    sandbox: Path, report: str
) -> None:
    """The bad sample: an incomplete evidence set — the audit fails before
    the registry is contacted, nothing is promoted, no pushed-digest
    artifact is published as evidence of success."""
    (sandbox / report).write_text("", encoding="utf-8")
    result = _run_wrapper(sandbox)
    assert result.returncode != 0
    assert report in result.stderr
    assert "incomplete" in result.stderr
    assert not (sandbox / "regctl.log").exists()
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_when_the_recorded_and_scanned_digests_differ(
    sandbox: Path,
) -> None:
    (sandbox / "reports" / "image-digest.txt").write_text(
        f"{OTHER_DIGEST}\n", encoding="utf-8"
    )
    result = _run_wrapper(sandbox)
    assert result.returncode != 0
    stderr = result.stderr
    assert DIGEST in stderr
    assert OTHER_DIGEST in stderr
    assert not (sandbox / "regctl.log").exists()
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


@pytest.mark.parametrize(
    "variable",
    [
        "IMAGE_DIGEST",
        "CI_REGISTRY",
        "CI_REGISTRY_IMAGE",
        "CI_REGISTRY_USER",
        "CI_REGISTRY_PASSWORD",
        "CI_COMMIT_SHA",
    ],
)
def test_wrapper_fails_closed_on_a_missing_input_naming_it(
    sandbox: Path, variable: str
) -> None:
    result = _run_wrapper(sandbox, **{variable: ""})
    assert result.returncode != 0
    assert variable in result.stderr
    assert not (sandbox / "regctl.log").exists()


def test_wrapper_fails_closed_on_a_malformed_scanned_digest(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, IMAGE_DIGEST="staging")
    assert result.returncode != 0
    assert "IMAGE_DIGEST" in result.stderr
    assert "staging" in result.stderr
    assert not (sandbox / "regctl.log").exists()


def test_wrapper_fails_closed_on_a_malformed_commit(sandbox: Path) -> None:
    # The published tag is the commit SHA: a non-sha value (a floating tag
    # would be one) fails the guard before anything is addressed.
    result = _run_wrapper(sandbox, CI_COMMIT_SHA="latest")
    assert result.returncode != 0
    assert "CI_COMMIT_SHA" in result.stderr
    assert not (sandbox / "regctl.log").exists()


def test_wrapper_copies_from_the_staged_digest_to_the_commit_tag(
    sandbox: Path,
) -> None:
    """One registry-to-registry copy (design D2): the source is the staged
    digest — a staging tag moved by a concurrent pipeline cannot change what
    is promoted — and the destination is the commit tag. The staging tag
    addresses nothing in the wrapper, and no docker:// transport prefix
    appears: the references are plain registry refs, as regctl takes them."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    argv = " ".join(_argv_log(sandbox))
    copy_lines = [
        line for line in _argv_log(sandbox) if line.startswith("image copy ")
    ]
    assert len(copy_lines) == 1, _argv_log(sandbox)
    assert f"{IMAGE_PATH}@{DIGEST}" in copy_lines[0]
    assert f"{IMAGE_PATH}:{COMMIT}" in copy_lines[0]
    assert "docker://" not in argv
    assert ":staging" not in argv
    assert "latest" not in argv


def test_wrapper_rereads_the_retained_digest_of_the_promoted_tag(
    sandbox: Path,
) -> None:
    """The fresh-output check the promotion runs: after the copy, the digest
    the registry retains for the commit tag is re-read — addressed by the
    published tag, after the copy, through regctl manifest get."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    lines = _argv_log(sandbox)
    manifest_lines = [
        line for line in lines if line.startswith("manifest get ")
    ]
    assert len(manifest_lines) == 1, lines
    assert f"{IMAGE_PATH}:{COMMIT}" in manifest_lines[0]
    assert lines.index(manifest_lines[0]) > next(
        i for i, line in enumerate(lines) if line.startswith("image copy ")
    )


def test_wrapper_writes_both_pushed_digest_artifacts_on_success(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    assert (sandbox / "reports" / "pushed-image-digest.txt").read_text(
        encoding="utf-8"
    ) == f"{DIGEST}\n"
    assert (sandbox / "reports" / "pushed-image.env").read_text(
        encoding="utf-8"
    ) == f"PUSHED_IMAGE_DIGEST={DIGEST}\n"


def test_wrapper_fails_closed_naming_the_authentication_failure(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_LOGIN_RC="1")
    assert result.returncode != 0
    assert "authentication" in result.stderr
    assert "copy" not in " ".join(_argv_log(sandbox))
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_when_the_copy_fails(sandbox: Path) -> None:
    result = _run_wrapper(sandbox, STUB_COPY_RC="1")
    assert result.returncode != 0
    assert "copy" in result.stderr
    assert not [line for line in _argv_log(sandbox) if line.startswith("manifest get ")]
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_when_the_registry_retains_no_digest(
    sandbox: Path,
) -> None:
    result = _run_wrapper(sandbox, STUB_NO_DIGEST="1")
    assert result.returncode != 0
    assert "digest" in result.stderr
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_naming_both_digests_on_a_mismatch(
    sandbox: Path,
) -> None:
    """The bad sample: the registry retains a different digest for the
    promoted tag — the wrapper fails closed naming both digests, and the
    evidence either way is published (the registry retained this digest)."""
    result = _run_wrapper(sandbox, STUB_DIGEST_DEFAULT=OTHER_DIGEST)
    assert result.returncode != 0
    stderr = result.stderr
    assert OTHER_DIGEST in stderr
    assert DIGEST in stderr
    assert (sandbox / "reports" / "pushed-image-digest.txt").read_text(
        encoding="utf-8"
    ) == f"{OTHER_DIGEST}\n"


def test_wrapper_authenticates_through_the_environment_only(
    sandbox: Path,
) -> None:
    """The password reaches regctl on standard input (into a job-local
    regctl configuration) and nowhere else: never an argument, never a
    contract."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    login_lines = [line for line in _argv_log(sandbox) if "login" in line]
    assert any("login stdin bytes:" in line for line in login_lines)
    assert all(
        "--password" not in line or "password-stdin" in line
        for line in _argv_log(sandbox)
    )
    assert SECRET not in result.stdout + result.stderr
    for path in sandbox.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8", errors="ignore")


# --- the verification key publication (prune-transient-artifacts, D4) ------------

KEY_TYPE = "application/vnd.demo-pipeline.cosign.pub"


def test_wrapper_publishes_the_key_artifact_before_the_copy(
    sandbox: Path,
) -> None:
    """The verification key moves to the registry (design D4): after the
    evidence audit and before the copy, the audited `reports/cosign.pub`
    is pushed as an OCI artifact whose subject is the staged digest, then
    fetched back and compared byte for byte — the fresh-output check —
    before the copy runs."""
    result = _run_wrapper(sandbox)
    assert result.returncode == 0, result.stderr
    lines = _argv_log(sandbox)
    put_lines = [line for line in lines if line.startswith("artifact put ")]
    assert len(put_lines) == 1, lines
    put = put_lines[0]
    assert f"--subject {IMAGE_PATH}@{DIGEST}" in put, put
    assert "--file reports/cosign.pub" in put, put
    assert f"--artifact-type {KEY_TYPE}" in put, put
    # The layer's media type is a registry-allowlisted standard type:
    # measured 2026-12-10, the GitLab Container Registry validates every
    # media type in a manifest against its list and rejected the custom
    # artifact type carried on the layer (MANIFEST_INVALID, unknown media
    # type) — while the manifest's artifactType field (the same custom
    # value, proven by the CBOM attestation's custom URI type passing) is
    # not the blocker. The key's identity stays the artifact type; the
    # layer's label is transport.
    assert "--file-media-type application/vnd.oci.image.layer.v1.tar+gzip" in put, put
    get_lines = [line for line in lines if line.startswith("artifact get ")]
    assert len(get_lines) == 1, lines
    get = get_lines[0]
    assert f"--subject {IMAGE_PATH}@{DIGEST}" in get, get
    assert f"--filter-artifact-type {KEY_TYPE}" in get, get
    assert "docker://" not in get
    order = [
        next(i for i, line in enumerate(lines) if line.startswith(shape))
        for shape in ("artifact put ", "artifact get ", "image copy ")
    ]
    assert order == sorted(order), lines


def test_wrapper_compares_the_fetched_key_byte_for_byte(
    sandbox: Path,
) -> None:
    """The fetch-back output is compared against the audited key: the stub
    serving the identical bytes passes, the fetch-back precedes the copy,
    and the promotion reaches the copy."""
    result = _run_wrapper(sandbox, STUB_KEY_FILE=str(sandbox / "reports" / "cosign.pub"))
    assert result.returncode == 0, result.stderr
    lines = _argv_log(sandbox)
    get_index = next(
        i for i, line in enumerate(lines) if line.startswith("artifact get ")
    )
    copy_index = next(
        i for i, line in enumerate(lines) if line.startswith("image copy ")
    )
    assert get_index < copy_index


def test_wrapper_fails_closed_when_the_key_push_fails(sandbox: Path) -> None:
    """The bad sample: a failed push exits non-zero naming the cause, and
    zero copy calls are recorded — no `<commit SHA>` tag is published
    without its verification key in the registry."""
    result = _run_wrapper(sandbox, STUB_ARTIFACT_PUT_RC="1")
    assert result.returncode != 0
    assert "push" in result.stderr
    assert "key" in result.stderr
    assert not [line for line in _argv_log(sandbox) if line.startswith("image copy ")]
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_when_the_fetched_key_is_empty(
    sandbox: Path,
) -> None:
    """The bad sample: a missing or empty fetch-back is a failed
    publication — non-zero naming the cause, zero copy calls."""
    result = _run_wrapper(sandbox, STUB_KEY_FETCH="empty")
    assert result.returncode != 0
    assert "empty" in result.stderr
    assert not [line for line in _argv_log(sandbox) if line.startswith("image copy ")]
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_when_the_fetched_key_differs(
    sandbox: Path,
) -> None:
    """The bad sample: fetched bytes differing from the audited key fail
    the fresh-output check — non-zero naming both, zero copy calls."""
    result = _run_wrapper(sandbox, STUB_KEY_FETCH="diff")
    assert result.returncode != 0
    assert "differs" in result.stderr
    assert "reports/cosign.pub" in result.stderr
    assert not [line for line in _argv_log(sandbox) if line.startswith("image copy ")]
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()


def test_wrapper_fails_closed_when_the_key_fetch_fails(sandbox: Path) -> None:
    """The bad sample: a failed fetch-back call itself is a failed
    publication — non-zero, zero copy calls."""
    result = _run_wrapper(sandbox, STUB_ARTIFACT_GET_RC="1")
    assert result.returncode != 0
    assert "fetch" in result.stderr
    assert not [line for line in _argv_log(sandbox) if line.startswith("image copy ")]
    assert not (sandbox / "reports" / "pushed-image-digest.txt").exists()
