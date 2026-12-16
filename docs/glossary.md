# The glossary

The words this repository uses, one sentence each, with the page that
explains the concept in depth. Read this first if the acronyms arrive
faster than the ideas.

**Attestation (in-toto)** — a signed statement binding a document (an SBOM,
a VEX, a CBOM) to an image digest; produced here by Cosign and verifiable
offline with the published public key. [Why it matters](why-the-gates.md).

**Blocking verdict / evidence verdict** — a blocking verdict fails the job
through the tool's own exit code; an evidence verdict publishes the artifact
for a human or a later gate to judge. The severity threshold that decides
lives in the computed argv, nowhere inline. [The mechanics](gitlab-pipeline.md).

**CBOM** — cryptographic bill of materials: the CycloneDX inventory of
cryptographic assets (certificates, keys, algorithms) in both the repository
source and the built image. [The CRA map](cra-evidence-map.md).

**Contract (dotenv)** — the single-line `KEY=VALUE` artifact a gate
preparation writes; consumed as injected data, never sourced, never secret,
carrying the tool's complete computed arguments. [The mechanics](gitlab-pipeline.md).

**CRITICAL/HIGH** — the severity band that blocks a release here;
MEDIUM/LOW findings are reported without blocking. [The thresholds](phases.md).

**Digest** — the sha256 hash of an image's content: immutable. A tag is a
mutable name pointing at a digest — retargetable by anyone with push rights,
which is exactly why every step of this pipeline addresses images by digest
and never by tag. [The signing story](why-the-gates.md).

**Fail closed** — a missing or weak input refuses the work, naming what is
missing, instead of continuing in doubt. The repository's default posture,
from the API boot to every gate preparation. [The examples](watch-it-fail.md).

**Gate** — a pipeline check that must pass before anything publishes; every
gate produces an evidence file attached to the image digest. [The eight](phases.md).

**IDOR** — insecure direct object reference: another user's object addressed
by its id. Here, reading another user's note answers `404`,
indistinguishable from a nonexistent id. [Try it yourself](quickstart.md).

**IaC / configuration scan** — a scan of build and deployment _definitions_
(Dockerfile, pipeline files, migration SQL) for misconfigurations — a
different failure class from vulnerable versions, needing a different
scanner. [Why](why-the-gates.md).

**Needs graph** — the explicit dependency edges between jobs; a job starts
only when every job it needs has succeeded, which is what makes a failed
gate stop everything downstream. [As a diagram](phases.md).

**OpenVEX / VEX** — vulnerability exploitability eXchange: machine-readable
"not affected, and why" statements the scanner re-checks on every run, so a
justification is provable rather than prose. [Why](why-the-gates.md).

**Preparation** — the stdlib-only Python job that validates a gate's inputs
and computes the tool's complete argv into its contract; the shell wrapper
that follows holds no validation of its own. [The mechanics](gitlab-pipeline.md).

**Promotion** — the pipeline's only publisher: audits the complete evidence
set, copies the staged image by digest to the `<commit SHA>` tag, re-reads
the digest the registry retains, and fails closed on any mismatch.
[Why the last step is gated](why-the-gates.md).

**SARIF** — the standard JSON format for static-analysis and scanner
reports; the format every source-scanning gate publishes here.

**SAST / SCA / DAST** — static analysis of _your source_; composition
analysis of _your dependencies_; dynamic testing of a _running deployment_.
The pipeline runs the first two as pre-publish gates; DAST is deliberately
out of scope. [The gates](why-the-gates.md);
[the exclusion](../README.md#what-this-demo-deliberately-leaves-out).

**SBOM** — software bill of materials: the machine-readable inventory of
every component in the image, produced here in SPDX and CycloneDX from one
catalogue pass. [Why](why-the-gates.md).

**Staging tag** — the mutable intra-pipeline handoff tag the build pushes to;
everything after the push addresses the image by digest, so overwriting
`staging` cannot change what is scanned or published. [The flow](phases.md).

**Wrapper** — the one-line POSIX-sh script under `ci/common/wrappers/` that
word-splits the contract's argv, runs the tool, and maps the exit code —
the same bytes local and CI execute. [The mechanics](gitlab-pipeline.md).
