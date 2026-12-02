"""The provider adapter wiring (dependency-driven scheduling, design D6).

The adapter is parsed with PyYAML (pinned in requirements.txt) and every job
is checked against the scheduling contract: explicit needs everywhere, stage
membership, the removed gates referenced nowhere, the image build chain
starting at pipeline start, and no gate policy (threshold, flag, exit-code
mapping) inline in the YAML.
"""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def _adapter() -> tuple[list[str], dict[str, dict]]:
    """Every declared job (templates only; the root file declares none)."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    stages = list(root.get("stages", []))
    jobs: dict[str, dict] = {}
    for template in sorted((REPO_ROOT / "ci" / "templates").glob("*.yml")):
        doc = yaml.safe_load(template.read_text(encoding="utf-8")) or {}
        for name, job in doc.items():
            if isinstance(job, dict) and "script" in job:
                jobs[name] = job
    return stages, jobs


def _needs(job: dict) -> list[str]:
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return [needs]
    return list(needs)


def test_every_job_declares_explicit_needs() -> None:
    _, jobs = _adapter()
    undeclared = sorted(name for name, job in jobs.items() if "needs" not in job)
    assert undeclared == [], (
        f"jobs without an explicit needs key (they would wait for their whole"
        f" stage): {undeclared}"
    )


def test_every_job_belongs_to_a_declared_stage() -> None:
    stages, jobs = _adapter()
    unassigned = sorted(
        name for name, job in jobs.items() if job.get("stage") not in stages
    )
    assert unassigned == [], f"jobs outside the declared stages: {unassigned}"


def test_needs_reference_declared_jobs_in_no_later_stage() -> None:
    stages, jobs = _adapter()
    for name, job in jobs.items():
        for need in _needs(job):
            assert need in jobs, f"{name} needs undeclared job '{need}'"
            assert stages.index(job["stage"]) >= stages.index(jobs[need]["stage"]), (
                f"{name} ({job['stage']}) needs '{need}'"
                f" ({jobs[need]['stage']}), a later stage"
            )


def test_no_template_references_the_removed_gates() -> None:
    _, jobs = _adapter()
    removed = ("vuln-db", "container-scan", "trivy-db", "trivy-image")
    for name, job in jobs.items():
        scripts = job.get("script", [])
        scripts = [scripts] if isinstance(scripts, str) else scripts
        for script in scripts:
            for token in removed:
                assert token not in script, (
                    f"{name}: script references the removed gate '{token}': {script}"
                )
    for template in (REPO_ROOT / "ci" / "templates").glob("*.yml"):
        assert "vuln-db" not in template.name
    assert not (REPO_ROOT / "ci" / "templates" / "vuln-db.yml").exists()


def test_the_image_build_chain_starts_at_pipeline_start() -> None:
    _, jobs = _adapter()
    assert _needs(jobs["docker-build"]) == [], (
        "docker-build must start at pipeline start (needs: []), so the"
        " image is staged while the analysis gates still run"
    )


def test_the_image_build_declares_no_cache() -> None:
    """The build cache is removed (design D1, revised decision): the build
    stays cold and ephemeral — no project cache on the job."""
    _, jobs = _adapter()
    assert "cache" not in jobs["docker-build"]


def test_the_grype_prefetch_precedes_both_grype_gates() -> None:
    _, jobs = _adapter()
    assert "grype-db" in _needs(jobs["sca-prepare"])
    assert "grype-db" in _needs(jobs["supply-chain-vex-prepare"])


def test_the_promotion_audits_the_complete_evidence_set() -> None:
    """The merged promotion pair (design D5): the promotion job itself needs
    the evidence of every gate (the wrapper audits it in-job before the
    copy), and the removed audit job is gone."""
    _, jobs = _adapter()
    needs = _needs(jobs["docker-promote"])
    for evidence_job in (
        "docker-build",
        "sast",
        "secrets",
        "sca",
        "iac",
        "supply-chain-sbom",
        "supply-chain-vex",
        "supply-chain-sign",
    ):
        assert evidence_job in needs, (
            f"docker-promote must audit the evidence of '{evidence_job}'"
        )
    assert "container-scan" not in needs
    assert "docker-promote-prepare" not in jobs


def test_a_failed_required_job_cancels_the_pipeline() -> None:
    """Any required job's failure stops the whole pipeline immediately: the
    root workflow cancels every running job (the user's decision of
    2026-12-02, overriding design D6's accepted sibling-completion cost)."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    auto_cancel = (root.get("workflow") or {}).get("auto_cancel") or {}
    assert auto_cancel.get("on_job_failure") == "all"


def test_a_newer_pipeline_cancels_the_outdated_ones() -> None:
    """A new pipeline on the same branch auto-cancels the outdated ones: the
    root workflow cancels every interruptible job of an older pipeline as
    soon as the new commit's pipeline starts, and every job inherits the
    default interruptible: true — so the whole older pipeline is canceled
    (the user's decision of 2026-12-02, never waste runtime). The project
    setting 'Auto-cancel redundant pipelines' must be enabled for the
    feature to apply at all (runner operator action, README)."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    auto_cancel = (root.get("workflow") or {}).get("auto_cancel") or {}
    assert auto_cancel.get("on_new_commit") == "interruptible"
    assert (root.get("default") or {}).get("interruptible") is True


def test_the_promotion_runs_on_the_pinned_skopeo_image() -> None:
    """The promotion job (design D2): its image is the root SKOPEO_IMAGE
    variable (pinned tag+digest in ci/tool-images.env), and buildah's (now
    skopeo's) entrypoint is cleared so the job shell runs."""
    _, jobs = _adapter()
    image = jobs["docker-promote"]["image"]
    assert image.get("name") == "$SKOPEO_IMAGE"
    assert image.get("entrypoint") == [""]


def test_root_image_variables_match_the_pinned_file() -> None:
    """Single source of image identity: every ci/tool-images.env entry is
    declared once in the root variables block with the same value, and the
    root declares no image variable the pinned file does not pin."""
    root = yaml.safe_load((REPO_ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8"))
    variables = root.get("variables") or {}
    pinned: dict[str, str] = {}
    for line in (REPO_ROOT / "ci" / "tool-images.env").read_text(
        encoding="utf-8"
    ).splitlines():
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.partition("=")
        assert sep, f"malformed entry in ci/tool-images.env: '{line}'"
        pinned[name] = value
    for name, value in pinned.items():
        assert variables.get(name) == value, (
            f"the root variables value for {name} does not match the pinned"
            f" reference in ci/tool-images.env"
        )
    extra = sorted(
        name for name in variables if name.endswith("_IMAGE") and name not in pinned
    )
    assert extra == [], f"image variables without a pinned entry: {extra}"


def test_the_installer_jobs_carry_the_version_scoped_tarball_cache() -> None:
    """Design D3: every job that runs an installer declares the tarball
    cache — one entry per tool, keyed on the tool version file, so a version
    bump changes the key and a retired version's tarball is never used."""
    _, jobs = _adapter()
    expected = {
        "supply-chain-sbom": "syft-release",
        "sca": "grype-release",
        "supply-chain-vex": "grype-release",
        "supply-chain-sign": "cosign-release",
        "grype-db": "grype-release",
    }
    for name, prefix in expected.items():
        caches = jobs[name].get("cache") or []
        caches = caches if isinstance(caches, list) else [caches]
        tarball = [c for c in caches if ".tarball-cache/" in (c.get("paths") or [])]
        assert len(tarball) == 1, f"{name}: no tarball cache declared"
        key = tarball[0].get("key") or {}
        assert key.get("prefix") == prefix
        assert list(key.get("files") or []) == ["ci/tool-versions.list"]
        assert tarball[0].get("policy") == "pull-push"
        # The helper only caches when the variable names the directory: the
        # cache declaration and the variable are one contract.
        assert (jobs[name].get("variables") or {}).get("TARBALL_CACHE_DIR") == (
            ".tarball-cache"
        )


def test_no_gate_policy_appears_inline() -> None:
    _, jobs = _adapter()
    policy_tokens = ("--fail-on", "--severity", "--exit-code", "--hard-fail-on")
    for name, job in jobs.items():
        scripts = job.get("script", [])
        scripts = [scripts] if isinstance(scripts, str) else scripts
        for script in scripts:
            for token in policy_tokens:
                assert token not in script, (
                    f"{name}: the gate policy token '{token}' belongs to the"
                    f" preparation, not to the adapter: {script}"
                )
