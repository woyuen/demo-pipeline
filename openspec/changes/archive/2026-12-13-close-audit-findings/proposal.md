# Proposal

## Why

The post-simplification security audit of 2026-12-13 (both CI adapters, the
gate logic, the wrappers, the installers, the image, the hooks, and the
application's test coverage) found the pipeline's enforcement posture sound —
fail-closed gates, least-privilege token grants, SHA-pinned actions,
digest-pinned images, evidence-audited promotion, and no exploitable quoting,
injection, or secret-leakage defect — and retained five findings. Four of them
are pipeline remediations this change closes now, because the supply chain is
this project's deliverable and two of them are acquisition-integrity holes: the
scanner binaries (Grype, Syft, Cosign, cdxgen) are verified only against
publisher-side checksums fetched over the same channel as the asset, and the
SAST rule-set tarball's digest is recorded but never compared against a
committed value, so a network-position attacker or a compromised upstream
release could swap what the security gates execute.

## What Changes

- **Committed-digest acquisition for the four release-asset tools.**
  `ci/common/tools/tool-versions.list` gains a committed sha256 asset digest
  for `GRYPE`, `SYFT`, `COSIGN`, and `CDXGEN_CBOM` (the pattern
  `REGCTL_SHA256` and `CYCLONEDX_CLI_SHA256` already use); the four installers
  verify bytes in-repo against the committed digest through the existing
  `committed_release_asset` helper and the runtime fetch of each release's
  published checksums file is removed. With no caller left,
  `cached_release_asset` is deleted from `ci/common/tools/lib.sh`, leaving one
  uniform release-asset path. The existing tools and their artifacts are
  unchanged: Grype still emits `reports/grype-sca.json` +
  `reports/grype-sca.sarif` (SCA) and the matcher reports, Syft the SBOM in
  SPDX + CycloneDX (`reports/sbom.spdx.json`, `reports/sbom.cdx.json`,
  `reports/sbom.syft.json`), Cosign the attestations, signature, and
  `reports/cosign.pub`, cdxgen the CBOM documents.
- **Committed byte-level pin for the SAST rule set.**
  `ci/common/semgrep/semgrep-rules.list` gains `SEMGREP_RULES_SHA256`, the
  sha256 of the pinned tarball; `ci/common/gates/semgrep_rules.py` compares
  the fetched tarball's digest against it and fails closed naming the
  mismatch, instead of recording the digest without comparing it.
- **The type check joins the lint job on both adapters.** The lint job's
  script set gains `pnpm typecheck` (`ci/gitlab/check.yml`,
  `.github/workflows/analysis.yml`), so the whole compilation universe —
  including `test/` and `vitest.config.ts`, which `pnpm build`'s project
  build does not compile and vitest's transform never type-checks — is
  enforced by CI and not only by locally bypassable hooks. No new job and no
  new token grant: the lint job's existing `contents: read` covers it (user
  decision 2026-12-13, the gate-logic job's two-command precedent). Both
  wiring suites enforce the lint job's two-command set.
- **Hermetic tests for the untested gate-infrastructure wrappers.** New pytest
  files cover `ci/common/wrappers/baseline-commit.sh` (the local diff-scan
  baseline the hooks inject) and the Python-tooling helpers
  (`py-tool.sh`, `lint-py.sh`, `test-py.sh` — the runners of the whole
  gate-logic suite), including the exit-code propagation the pipeline's
  verdicts ride and deliberate-mutation negative checks.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `build-toolchain`: the `Pinned scanner tooling` requirement changes — the
  Grype, Syft, Cosign, and cdxgen release assets are verified against
  committed digests instead of each release's published checksums file, and
  the Semgrep rules configuration's recorded tarball digest becomes a compared
  pin rather than a recorded observation.
- `build-toolchain`: the `Implemented gate jobs` requirement changes — the
  lint job's gate set gains the type check over the whole compilation
  universe, whose failure blocks the pipeline.

## Impact

- `ci/common/tools/`: `tool-versions.list` (+4 committed asset digests),
  `lib.sh` (delete `cached_release_asset`), `install-grype.sh`,
  `install-syft.sh`, `install-cosign.sh`, `install-cbom.sh` (switch to
  `committed_release_asset`).
- `ci/common/gates/semgrep_rules.py` and
  `ci/common/semgrep/semgrep-rules.list` (the tarball pin and its
  comparison).
- `ci/gitlab/check.yml`, `.github/workflows/analysis.yml`,
  `ci/common/gates/tests/test_adapter_wiring.py`,
  `ci/common/gates/tests/test_github_adapter_wiring.py` (the lint job's
  second command and the parity that enforces it; the grants map is
  unchanged).
- New test files under `ci/common/gates/tests/` for the wrappers named above.
- `README.md`: the digest refresh procedure extends to the four asset
  digests and the rules-tarball pin.
- No product code, no API route, no container image, no dependency version
  changes. Nothing is **BREAKING**.

## Out of scope

- The audit's fifth finding: the notes domain (auth/notes/admin routes,
  password hashing, JWT, data access, and the OWASP behaviors they carry)
  does not exist yet — no spec, no code, no tests. Building it is the project's
  next product effort, its own changes per the project configuration; this
  change closes the pipeline findings only.
- The below-threshold audit notes (recorded for a later decision): named
  guards for the contract variables the wrappers consume with generic
  `set -u` errors (`SC_VEX_FILE`, `SCA_SELECT_CATALOGERS`), the documented
  `CI_REGISTRY_TLS_DISABLED` local-emulation accommodation in the promotion,
  the grype-db freshness presence probe, `--require-hashes` for the dev-only
  `requirements.txt` bootstrap, and the `node:sqlite` vs `better-sqlite3`
  stack drift to settle when the domain change lands.
