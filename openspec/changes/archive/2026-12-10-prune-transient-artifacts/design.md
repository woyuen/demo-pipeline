# Design

## Context

See `proposal.md` — Why, for the motivation. The state that shapes this design:

- Every GitLab job artifact keeps the platform default retention (no
  `expire_in` anywhere in `ci/templates/*.yml`); on GitHub only the `grype-db`
  artifact declares `retention-days: 1`. Everything else — contracts, the
  transport copies, evidence alike — lives ~30/90 days.
- GitLab's artifact model declares paths per job, so a consuming preparation
  re-declares its input documents to move them forward: `cbom.cdx.json` is
  stored four times per pipeline (merge-prepare, merge, sign-prepare, sign).
  GitHub's named-per-step uploads have no such duplication.
- The promotion (`ci/run-docker-promote.sh`) already audits the complete
  evidence set in-job, before the copy, and re-reads the retained digest after
  it. regctl 0.12.0 is already pinned there (`ci/tool-versions.list`,
  committed-digest installer `ci/install-regctl.sh`).
- The sign job publishes `reports/cosign.pub` only as a CI artifact; the
  registry holds the attestations and signature that only this key verifies.
- The GitHub `secure` workflow is artifact-self-contained (in-run twins for
  the cross-stage producers), so **no artifact crosses a workflow-run
  boundary**: each completed run can be pruned independently and safely.
- The hermetic wiring suites (`test/gates/test_adapter_wiring.py`,
  `test/gates/test_github_adapter_wiring.py`) already enforce adapter
  conformance entry for entry — the natural place for retention conformance.
- Platform facts: GitLab expires an artifact at `expire_in` from upload, and a
  `needs:`/`dependencies:` consumer that starts after expiry fails with an
  expired-artifact error — the window must outlive the last consumer (the
  promotion, at pipeline end). GitHub's `retention-days` floor is one day.
  The measured green run (2026-12-09) took ~10-15 minutes wall clock.

## Goals / Non-Goals

**Goals:**

- Transient storage pruned on both providers — sub-day on GitLab
  (`expire_in: 1 hour`), minutes-plus-fallback on GitHub — with zero effect on
  verdicts, evidence, or the evidence-publication contract.
- One committed classification consumed by the cleanup and asserted by the
  wiring suites, so the two providers cannot drift and no artifact is
  unclassified.
- The verification key durable in the registry, linked to the promoted digest,
  pushed by the promotion before the copy and verified by a fresh-output
  fetch-back.

**Non-Goals:**

- No change to what is uploaded — the upload set stays byte-identical; only
  retention and post-run deletion are added.
- No mid-run deletion on GitLab (the platform's API path would need a
  project-token secret; pipeline variables may hold configuration, never
  secrets — `expire_in` is the whole GitLab story).
- No durable-retention values in YAML (platform default stays).
- No cleanup emulation under `act` — `workflow_run` is a real-run-only
  trigger; documented in the README's standing act limitations, like the
  token-permission facts already are.

## Decisions

### D1: The classification rule and its single source

An artifact is **transient** if and only if it exists only to cross a job
boundary: (a) a gate contract dotenv, (b) a copy of a document re-published
purely as transport for the next job (the GitLab bundles of
`cbom-merge-prepare` and `supply-chain-sign-prepare`), (c) the prefetched
Grype database artifact on GitHub. Everything a job produces as its canonical
output — gate reports, SBOM/CBOM/VEX documents, attestation bundles, the public
key, digest records — is **evidence**. The pre-validation merged CBOM is
transient (durable counterpart: the schema-validated publication of
`cbom-merge`; on GitHub `cbom-merged` is transient, `cbom-validated` durable).

The list lives in one committed data file, `ci/transient-artifacts.list`,
one line per transient identity — the GitHub upload name and the GitLab job
whose artifact block it corresponds to (a `-` where one side has no
counterpart, as for `grype-db`, which GitLab passes by cache). The cleanup
wrapper reads it as its only deletion list; the wiring suites assert every
adapter declaration is classified and matches it. An artifact declaration
with no entry fails the suites — fail closed on the classification itself.

Alternatives rejected: encoding the classes only in the tests (the cleanup
needs a machine-readable list; two encodings drift); a Python module under
`ci/gates/` (it is data, not logic, and the cleanup wrapper runs on the hosted
runner, not on the Python image).

### D2: GitLab window — `expire_in: 1 hour`, one value everywhere

The last consumer of the early transients is the promotion, at pipeline end;
the window must cover the measured ~10-15 minutes plus queue variance. One
hour sits ~4x above the measurement, and at daily storage scale it is
indistinguishable from any shorter sub-day value. The value is uniform across
the transient class — per-job windows would add tuning surface for no
measurable gain.

Alternatives rejected: 10 minutes (breaks even the happy path — the promotion
would download expired inputs); 30 minutes (marginal saving, residual
queue risk); per-job values (complexity without evidence of need). GitLab's
expiry sweep is periodic, so an expired artifact may outlive its deadline
briefly — harmless here. The README also recommends enabling the project
setting "keep artifacts from the most recent successful pipeline" (operator
action, the auto-cancel pattern): history prunes itself while the last green
pipeline stays browsable.

### D3: GitHub — one-day fallback plus a `workflow_run` cleanup

Every transient upload declares `retention-days: 1` (the platform floor), the
fallback if the cleanup ever fails to fire. The cleanup itself is a new
`.github/workflows/cleanup.yml`: `on.workflow_run` over the four stage
workflows with `types: [completed]`, firing on success **and** failure; a
single job on the hosted runner (no container — the shape of the other
runner-hosted jobs), `permissions: actions: write` at job level only, one
step calling a committed wrapper `ci/run-cleanup.sh`.

The wrapper is a POSIX-sh member of the `run-*.sh` family: fail-closed guards
(the triggering run id, the API base, the token variable, the classification
file — each named when missing), then list the completed run's artifacts via
the Actions REST API and delete exactly those whose names appear in the
committed list, the token reaching the client through its environment variable
only. The client is the hosted runner's own `gh` CLI — a tracking dependency
(the PyYAML apk precedent: a runner-provided client, not a digest-pinnable
image), documented in the README.

Ordering is safe by construction: the cleanup runs only after the run
completes, and no artifact crosses a workflow-run boundary, so no consumer
can be deprived mid-run. Fork pull requests are unaffected beyond intent: the
cleanup's workflow file lives on the default branch and runs with the
repository's token, deleting only that completed run's transient names.

Alternatives rejected: `actions/delete-artifact` steps per name (static steps
would carry the deletion policy in provider YAML — violating D1's one-source
rule and the wiring suites' single-call-step rule); `curl` (manual auth-header
handling widens the token's exposure surface in `ps`; manual pagination);
deletion-on-consumption inside each workflow (couples gate jobs to retention
policy).

### D4: `cosign.pub` to the registry, from the promotion, before the copy

The promotion wrapper — the pipeline's only publisher — gains one registry
call between its evidence audit and its copy: push the audited
`reports/cosign.pub` as an OCI artifact whose **subject** is the staged
digest, with regctl (already installed and pinned in that job), using the
job's ephemeral credentials. Then the fresh-output check the promotion
already applies to the retained digest: fetch the key artifact back and
compare it byte for byte with the audited key; a missing, empty, or differing
fetch exits non-zero **before the copy**, so no `<commit SHA>` tag ever
exists without its verification key in the registry. The exact regctl
subcommand and flags are verified against the pinned 0.12.0 release sources
the same way the promotion's three existing calls were verified; the
referrers-subject form is confirmed on the first real run (cosign's
attestation pushes to both registries already prove the referrer shape works
there).

Alternatives rejected: pushing from the sign job (a second publisher — the
promotion is the only publisher by design); attaching the key as a fifth
Cosign attestation (the key would be signed by itself — circular — and an
in-toto predicate is the wrong content type for raw key material); `oras` (a
new tool for one call; regctl is already pinned); an explicit tag namespace
such as `:cosign-pub-<sha>` (a weaker link than the digest subject; kept as
the fallback shape if referrers misbehave — a one-wrapper change).

### D5: Enforcement — hermetic wiring tests, one level

All new tests are unit-level and hermetic, on the existing suites:

- `test/gates/test_adapter_wiring.py` (GitLab): every artifact-publishing job
  in `ci/templates/*.yml` is classified via the committed list; transient
  blocks carry `expire_in: 1 hour`; evidence blocks carry none. Deliberately
  bad fixture samples (an evidence job marked transient, a transient job
  missing its window, an unclassified job) fail the check, each named.
- `test/gates/test_github_adapter_wiring.py` plus a new cleanup wiring test:
  every upload step classified; transient uploads carry `retention-days: 1`,
  evidence uploads none; the cleanup workflow declares the four-workflow
  trigger, job-level `actions: write`, and pinned actions; the deletion list
  equals the committed file; the wrapper's guards fail closed and it deletes
  exactly the listed names with a stubbed client on `PATH`, no network.
- `test/gates/test_docker_promote.py`: a stubbed regctl records the call
  sequence — key push with the digest subject before the copy, fetch-back
  compare; each failure sample (missing key, mismatching fetch, failed push)
  exits non-zero, and the stub records **zero** copy calls after a failed key
  publication.

Why this level and no higher: nothing in the product's HTTP surface changes,
so there is no integration/e2e surface to exercise; the wrappers' observable
behavior (exit codes, call order, guards) is fully capturable with stubs; and
the platform's real retention behavior (expiry, deletion timing, referrers) is
a provider fact — observed on the first real run and documented, never
simulated. No new tool image or version is introduced; `ci/tool-images.env`
is untouched. The OIDC trust flow is unchanged and not restated here (no new
authentication: the key push rides the promotion's existing per-job registry
credentials).

Provider adapter boundary: provider-specific — `ci/templates/*.yml`
(`expire_in` values), `.github/workflows/*.yml` (`retention-days` values),
`.github/workflows/cleanup.yml` (trigger and permissions wiring only);
provider-agnostic — `ci/transient-artifacts.list`, `ci/run-cleanup.sh`,
`ci/run-docker-promote.sh`, and every test above.

## Risks / Trade-offs

- [The window under-runs a future, slower pipeline] → the wiring test pins the
  constant; the README documents the measurement and the revisit condition
  (a pipeline consistently exceeding ~45 minutes).
- [A red pipeline's contracts are gone when someone debugs an hour later] →
  evidence artifacts stay durable; contracts are recomputable locally through
  the committed gate entry, which runs the same preparation fail-closed with
  the same messages.
- [The cleanup fails to fire or fails mid-run] → transients die at 24 hours
  anyway (`retention-days: 1`), and the failed cleanup is visible as its own
  red run without touching the triggering run's conclusion.
- [The `gh` client drifts or is missing on the runner] → a tracking dependency
  documented like the PyYAML apk pin; the wrapper's `command -v` guard fails
  closed naming it.
- [A key artifact exists for a digest that is staged but never promoted] → the
  same shape as the attestations, which also attach before the promotion; it
  is bounded by the staging namespace and links only to the digest.
- [Referrers-subject misbehaves on a registry] → fallback is the explicit-tag
  form (D4's rejected alternative), a one-wrapper change; confirmed on the
  first real run.
- [The GitLab keep-latest setting is off] → the last green pipeline's evidence
  eventually expires too; the README recommends the operator action, the same
  pattern the auto-cancel setting follows.
