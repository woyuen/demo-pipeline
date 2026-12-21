# demo-pipeline

[![github](https://github.com/woyuen/demo-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/woyuen/demo-pipeline/actions/workflows/ci.yml)
[![gitlab](https://gitlab.com/woyuen/demo-pipeline/badges/main/pipeline.svg?key_text=gitlab)](https://gitlab.com/woyuen/demo-pipeline/-/pipelines)

A deliberately small Node.js/TypeScript API for private notes, built to
demonstrate a secure software supply chain end to end. Product code stays
minimal; the pipeline, its gates, and the security behaviors they prove are the
deliverable.

## The three facts

1. **Every tool runs from an immutable identity.** Every container image is
   referenced as `tag@sha256:<digest>` — a bare tag fails the pipeline
   ([the digest guard](ci/common/gates/check_digests.py), wired in
   [both adapters](docs/gitlab-pipeline.md)) — and every release-installed
   tool is pinned by version **plus** the committed sha256 of its release
   asset, verified fail-closed before anything installs
   ([the pin discipline](docs/pins.md)).
2. **Nothing publishes before the gates pass.** The pipeline is
   stage → scan → evidence → promote: the image is built and staged, scanned
   by digest, wrapped in signed SBOM/VEX/CBOM evidence, and only then copied
   to its published `<commit SHA>` tag — and the promotion re-reads the digest
   the registry retains and fails closed on any mismatch
   ([the promotion wrapper](ci/common/wrappers/run-docker-promote.sh), narrated in
   [the phases](docs/phases.md)). A CRITICAL/HIGH finding blocks unless a
   committed [OpenVEX statement](vex/openvex.json) justifies it.
3. **Every claim is measured, and the process is on display.** Pipeline
   durations cite their run and date ([the measurements](docs/performance.md)),
   the dated changes behind this state are archived and narrated
   ([the decision log](docs/decisions.md),
   [the archive](openspec/changes/archive/)), and each gate is proven against
   a deliberate bad sample you can watch fail ([watch it fail](docs/watch-it-fail.md)).

## The pipeline, in one picture

```
 stage ──────────────► scan ─────────────────► evidence ────────────────► promote
 docker-build          grype over the          syft SBOM (SPDX + CDX)    regctl copy by digest
 pushes :staging       staged digest           grype + committed OpenVEX publishes <commit SHA>
 records digest D      (CRITICAL/HIGH block    cbom (repo + image)       only if the retained
                       unless OpenVEX          cosign attestations,      digest equals the
                       justifies)              offline-verifiable        scanned one
```

The eight phases — which attack each answers, which file each produces — are
one table in [docs/phases.md](docs/phases.md).

## For the reader in a hurry

- **Verify it yourself in five minutes**: the pinned `pnpm` command surface
  and the register → login → IDOR-attempt walkthrough —
  [docs/quickstart.md](docs/quickstart.md).
- **Why the complexity exists**: each pipeline artifact mapped to the
  obligation it evidences under Regulation (EU) 2024/2847 — the evidence is
  produced; compliance is work still ahead, and the page names exactly what
  remains — [docs/cra-evidence-map.md](docs/cra-evidence-map.md);
  and the gates themselves in plain words, with the attack each one stops —
  [docs/why-the-gates.md](docs/why-the-gates.md).
- **Prove the gates lie to you never**: the deliberate bad samples —
  [docs/watch-it-fail.md](docs/watch-it-fail.md).

## What this demo deliberately leaves out

Every exclusion below is a decision, recorded where it was made — not an
oversight:

| Left out                                                                                                            | Why                                                                                                                                                                                                                                                                                                                     |
| ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| DAST — dynamic testing against a running deployment                                                                 | The gates here prove the _artifact_ before it ships; DAST proves a _deployment_ after. The notes API's security behaviors (IDOR, privilege escalation, injection payloads answered literally) are proven hermetically by its own test suite instead — a DAST stage is a genuine next phase, not a gap.                  |
| Publishing outside the platform registry                                                                            | The promotion gate and its digest-equality audit are the product; the demo publishes the `<commit SHA>` tag into the project's own registry and stops there. A public upload would add a credential surface and a distribution responsibility with no gate story to prove.                                              |
| Cosign keyless signing (Fulcio/Rekor, transparency log)                                                             | Rejected on measured platform facts: the registry token endpoint authenticates HTTP Basic only, so no OIDC exchange exists for registry credentials, and keyless needs outbound access to a transparency log — the per-job ephemeral key pair is the signing path ([docs/github-pipeline.md](docs/github-pipeline.md)). |
| Secret vault, rotation, secret-manager integration                                                                  | Every credential arrives from the environment at runtime and fails closed naming what is missing; the demo proves no secret ever reaches the repository. Operating a vault is an operator concern, not a pipeline gate.                                                                                                 |
| Dependency-update bots (Renovate, Dependabot)                                                                       | A version or digest bump is a reviewable change with a written procedure ([docs/pins.md](docs/pins.md)); a bot would silently mutate the pinned identities every gate is proven against.                                                                                                                                |
| Runtime protection and cluster posture (Falco, admission control, manifests applied to a cluster)                   | The demo ends at the published tag — what runs in a cluster afterward is a different demo; the IaC gate covers the configuration that exists in the repository.                                                                                                                                                         |
| Product breadth: refresh tokens, logout, password reset, email verification, rate limiting, frontend, multi-tenancy | The product is the smallest surface that demonstrates the OWASP-relevant behaviors ([docs/notes-api.md](docs/notes-api.md)); every added feature is one more thing the gates would have to prove.                                                                                                                       |
| CBOM policy verdicts                                                                                                | The CBOM is evidence without a policy verdict today ([docs/cra-evidence-map.md](docs/cra-evidence-map.md)) — scanning it is a deliberate later change, not an omission.                                                                                                                                                 |
| Compliance claims, anywhere                                                                                         | The CRA page says _aligned_ — the evidence is produced and the four remaining limits are named ([docs/cra-evidence-map.md](docs/cra-evidence-map.md)).                                                                                                                                                                  |

## The depth

The operational manual moved out of this file, by audience:

| Page                                                   | Audience                                                |
| ------------------------------------------------------ | ------------------------------------------------------- |
| [docs/commands.md](docs/commands.md)                   | the pinned command surface and the git hooks            |
| [docs/gitlab-pipeline.md](docs/gitlab-pipeline.md)     | the GitLab adapter and its contracts                    |
| [docs/github-pipeline.md](docs/github-pipeline.md)     | the GitHub adapter and its contracts                    |
| [docs/pins.md](docs/pins.md)                           | pin and digest refresh procedures                       |
| [docs/local-development.md](docs/local-development.md) | local development and the pipeline emulation entry      |
| [docs/notes-api.md](docs/notes-api.md)                 | the notes API's local run                               |
| [docs/verify-gates.md](docs/verify-gates.md)           | the gates proven against real scanners                  |
| [docs/why-the-gates.md](docs/why-the-gates.md)         | the gates in plain words: the attack each one stops     |
| [docs/glossary.md](docs/glossary.md)                   | the vocabulary, one sentence each                       |
| [docs/reading-a-run.md](docs/reading-a-run.md)         | what a green and a red run look like, on both platforms |
| [docs/repository-map.md](docs/repository-map.md)       | where everything lives in the tree                      |

The full reading order — ten minutes, an hour, or maintainer depth — is the
table of contents at [docs/README.md](docs/README.md). The maintainer's
rules live in [AGENTS.md](AGENTS.md); the regulation evidence map, the
phases, the decision log, the failure tour, the quickstart, the gate
explanations and the measurements are the pages linked above. The French
rendering of this landing story is [README.fr.md](README.fr.md), with the
French pages indexed at [docs/fr/](docs/fr/) (the English pages stay
canonical).

Licensed under the [MIT license](LICENSE).
