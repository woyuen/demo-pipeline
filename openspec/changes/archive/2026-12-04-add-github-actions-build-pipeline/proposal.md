# Proposal

## Why

The check-stage change (archived `2026-12-04-add-github-actions-check-pipeline`)
proved the GitHub adapter patterns on real runs: literal digest-pinned images,
contracts as named artifacts loaded as data, the container-runtime fallback for
images the runner cannot host, and a hermetic wiring suite enforcing the
adapter's thinness. The same claim the pipeline exists to prove — the gates are
provider-agnostic and a second provider wires them unchanged — now extends to
the next stage: the GitLab `build` stage (the production build, the hermetic
test suite, the gate-logic tests, SAST, SCA) becomes the second GitHub
workflow.

## What Changes

- Add `.github/workflows/build.yml`: one job per `ci/templates/build.yml` job —
  `build`, `test`, `gate-logic`, `sast-prepare`, `sast`, `sca-prepare`, `sca` —
  each running the identical command its GitLab counterpart runs (a pnpm
  script, a gate module through the pinned interpreter, or a committed `ci/`
  wrapper), on the same digest-pinned images, with a `needs` graph mirroring
  the GitLab one. No gate flag, threshold, or exit-code mapping appears in the
  workflow.
- One deliberate, documented deviation from job-for-job parity: GitHub
  Actions has no cross-workflow `needs`, so the workflow declares its own
  `grype-db` prefetch job (the twin of the check workflow's) and
  `sca-prepare` needs it within the workflow — the only way the GitLab edge
  `sca-prepare needs [grype-db]` survives as a real dependency. The twin
  reuses the same cache keys and the same committed prefetch script, whose
  18-hour stamp logic makes the second prefetch a no-op whenever a fresh
  database is already cached.
- Contract transport unchanged from the check workflow: `sast-prepare` and
  `sca-prepare` upload their dotenv contracts as named artifacts
  (`sast-contract`, `sca-contract`), and the consuming jobs download them and
  call the committed loader `ci/load-contract.sh`, which turns the single-line
  `KEY=VALUE` data into job environment variables without sourcing it. No new
  `ci/` file.
- Hosting per the measured platform facts: `build`, `test` (Node), and
  `gate-logic`, `sast-prepare`, `sca-prepare` (Python) run as `container:`
  jobs; `sast` (the musl, bash-less Semgrep image) and `sca` (the pinned
  Alpine base) run through the container runtime on the runner — the
  measured fallback forms the check workflow already froze, with the same
  read-only workspace mount and read-write report mounts, and the same
  measured accommodations (runner uid, writable bin mount, pre-created
  writable directories).
- Evidence published even on failure: `reports/semgrep.sarif` and
  `reports/grype-sca.json` + `reports/grype-sca.sarif` are uploaded with
  `if: always()`.
- The wiring suite (`test/gates/test_github_adapter_wiring.py`) is extended to
  both workflow files through a parameterized core over
  (workflow, template, jobs) descriptors — the second caller now exists, so
  the extraction is the project's own rule, not a premature abstraction; the
  in-memory non-conforming-mutation coverage rides along for the new file.
- The shared guards' coverage is verified for the new file and extended only
  if a form escapes it: the repository-owned Semgrep image-pinning rule and
  the lefthook schema command already glob `.github/workflows/*.yml`.
- Update `README.md`: the build workflow joins the GitHub adapter section,
  the prefetch-twin deviation is documented beside the concurrency deviation,
  and the digest-refresh procedure now names four places.

## Capabilities

### New Capabilities

None. The GitHub workflow is a second provider adapter over the same gates;
its requirements extend the capability that already owns provider adapters,
exactly as the check-stage change did.

### Modified Capabilities

- `build-toolchain`: add the GitHub build-stage requirements — job-for-job
  parity with the GitLab build template, the per-workflow
  vulnerability-database prefetch twin as the carrier of the cross-stage
  `needs` edge, evidence published on failure, and the wiring suite extended
  to both workflow files; amend the scheduling requirement (each workflow is
  its own scheduling universe, the prefetch need is declared per workflow) and
  the prefetch requirement (the database is downloaded once per workflow run,
  the twin reusing the shared cache).

## Impact

- New files: `.github/workflows/build.yml` (adapter only).
- Modified: `test/gates/test_github_adapter_wiring.py` (parameterized over
  the two workflow/template/job descriptors), `README.md`; the Semgrep
  image-pinning rule `ci/semgrep/pipeline-images.yml` only if a new form
  escapes its patterns.
- Reused unchanged, byte for byte: `ci/gates/` modules (`sast`, `sca`),
  `ci/run-sast.sh`, `ci/run-sca.sh`, `ci/run-secrets.sh` (unchanged, check
  stage), `ci/install-grype.sh`, `ci/grype-db.sh`, `ci/load-contract.sh`,
  `ci/semgrep-rules.sh`, `ci/lib.sh`, `ci/tool-images.env` (no new image, no
  new pin — every image the build stage uses is already pinned), the pnpm
  command surface, the local hooks' gate entry.
- No production code, no API route (nothing BREAKING), no product behavior,
  no registry, no secrets, no new tool or tool version; every existing gate
  keeps its blocking policy and its artifacts. Semgrep produces
  `reports/semgrep.sarif`; Grype produces `reports/grype-sca.json` and
  `reports/grype-sca.sarif` — the same artifacts the GitLab jobs produce.
- Out of scope (explicitly not covered): the `package` (image build with
  staging push) and `secure` (supply-chain, promotion) stages on GitHub
  (later changes, following the same patterns); the GitHub Container
  Registry, GHCR promotion, and OIDC token exchange (boundary fixed in the
  check change's design D11; none of it is wired here); any repository
  secret; self-hosted runners; reusable-workflow indirection
  (`workflow_call`), matrix builds, third-party actions; and any change to
  gate logic, verdicts, or blocking policy.
