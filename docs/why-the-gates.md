# Why each gate exists, in plain words

Each gate in this pipeline exists because a specific attack against getting
software to users is cheap to attempt and expensive to clean up after. The
complexity is not the goal — it is the price of _proving_ the negative:
every release can point at the file that shows the attack was checked for.
This page explains each gate for the reader who has never run one; the
condensed phase → attack → evidence table is in
[phases.md](phases.md), the vocabulary is the [glossary](glossary.md), and
the failing runs you can reproduce are in
[watch-it-fail.md](watch-it-fail.md).

## SAST — reading your own diff before the merge

**What it is:** static application security testing — a tool reads the
source code (not the running program) looking for bug patterns known to be
exploitable: injection sinks, dangerous defaults, unsafe calls.

**The attack:** a developer, three days before a deadline, pastes a snippet
from a forum that builds a database query by string concatenation —
`"SELECT * FROM users WHERE email = '" + email + "'"`. It works in testing,
the feature ships, and the endpoint hands every attacker the database by
typing `' OR 1=1 --` in a form field. Nobody re-read the diff; humans are
exactly the wrong instrument for spotting the one dangerous line in two
hundred.

**What it proves here:** the scan runs on every merge request over the
changed lines, and its report (`reports/semgrep.sarif`) blocks the pipeline
on a finding. A repository-owned rule even refuses a bare image tag in the
pipeline's own definitions — the pipeline scanning itself.

## Secrets — the credential that outlives every rotation

**What it is:** a scanner that reads the changed files for credential
shapes — API keys, tokens, private-key material — before the commit becomes
history.

**The attack:** a developer hardcodes a real API key to get a test passing,
commits it with "TODO: remove before merge", and forgets. The key is now in
git history forever: deleting it in a later commit removes it from the
_current_ files, not from the past — every clone carries it, and rotating it
un-publishes nothing that was already copied.

**What it proves here:** the scan (`reports/kingfisher.sarif`) runs in
pre-commit on the exact staged content and in the pipeline over the
diff — the scanner is deliberately the _last reader_ before the push makes
the mistake permanent. It runs offline, so the check never leaks the
candidate secret it just found.

## IaC / configuration — the error no vulnerability scanner can see

**What it is:** a configuration scan over the build and deployment
definitions — the Dockerfile, the pipeline files, the infrastructure as
code — checking them against rules for known-bad setups.

**The attack:** the container runs as root with a writable filesystem and
one capability too many. Every dependency in it is patch-fresh, so the
vulnerability scanners pass green — and the first dependency that _does_ get
a CVE now executes with the keys to the host, because the containment that
was supposed to matter was never there. Misconfiguration is a different
failure class from a vulnerable version, and it needs a different scanner.

**What it proves here:** the Trivy configuration scan
(`reports/trivy-iac.sarif`) covers the build and deployment configuration
and blocks on CRITICAL/HIGH findings unless a committed, justified ignore
entry covers them — the exception is a reviewed file, not a shrug.

## SCA — the dependency that turned bad after you pinned it

**What it is:** software composition analysis — the scan of your _declared
dependency graph_ (the lockfile, not your own code) against a database of
known vulnerabilities.

**The attack:** you pin a popular parsing library at a healthy version.
Two weeks later a CVE lands on it, exploited in the wild, and the fix is in
the next version. Nothing in your repository changed, no code review will
ever see it, and your release keeps flowing — this is how most real-world
breaches start: not in the code you wrote, in the code you imported.

**What it proves here:** the Grype scan over the repository source
(`reports/grype-sca.json` / `.sarif`) catalogues the committed lockfile and
manifests against a freshly prefetched database on every run, and a
CRITICAL/HIGH finding **blocks the release** unless a committed VEX
statement justifies it (the next section).

## SBOM — knowing what is inside before you have to ask

**What it is:** a software bill of materials — a machine-readable inventory
of every component in the built image, produced at build time in standard
formats (here: SPDX and CycloneDX, both CRA-recognised).

**The attack:** six months after the release, a severe CVE is published for
a package you do not remember using — a transitive dependency of a
transitive dependency. Without an inventory, the response starts with an
archaeology project: is that package in the image? At which version? Was
it in last month's build? Every day of not knowing is a day of exposure.

**What it proves here:** one Syft catalogue pass over the staged image
digest produces the inventory in both formats plus the native catalogue
(`reports/sbom.spdx.json`, `reports/sbom.cdx.json`,
`reports/sbom.syft.json`), signed and attached to the image — the question
"are we affected?" becomes a lookup, not an audit.

## VEX — the "not affected" a machine can re-check

**What it is:** vulnerability exploitability eXchange — machine-readable
statements saying, per vulnerability, that this product is not affected and
_why_ (e.g. the vulnerable code is never executed).

**The attack:** a HIGH finding lands on a TLS code path your application
never calls. Without a structured way to say "not affected", the finding
blocks every release forever — so a human writes "won't fix" in a ticket,
and nobody can later verify whether the reasoning still holds. The other
direction is worse: the same prose culture waves through findings that _do_
apply.

**What it proves here:** the committed OpenVEX document
(`vex/openvex.json`, published byte-for-byte as `reports/vex.openvex.json`)
names the affected package exactly as the scanner reports it, with the
justification and the evidence in the statement; the matcher records every
justified finding in its report (`reports/grype.json`) — the reasoning is
re-checkable on every scan, and a dropped statement brings its finding back
into the blocking set.

## Signing — the artifact you verified is the artifact you ship

**What it is:** cryptographic attestations binding the evidence documents
and the image itself to its immutable digest, signed with a key generated
inside the pipeline job and never stored.

**The attack:** the scan passed and the SBOM is green — and then, between
the scan and the release, the tag is retargeted or a layer is swapped.
What you verified and what you ship are two different artifacts, and
nothing in the process can tell you, because a tag is just a mutable name.

**What it proves here:** every step after the build addresses the image by
digest, and Cosign attaches the SBOM, VEX and CBOM as signed in-toto
attestations to that digest (`reports/cosign-*.bundle.json`,
`reports/cosign.pub`) — offline-verifiable by anyone holding the published
key.

## Promotion audit — guarding the last, quietest step

**What it is:** the publish step's own audit: before anything is published,
the job checks that the complete evidence set exists, is non-empty, and
that the digest it holds is exactly the digest the scan consumed — then
copies the image **by digest** to its published tag and re-reads what the
registry actually retained.

**The attack:** everything above passed, and the last step — the copy —
runs with no gate of its own. A stale build, an unscanned image, a
half-finished concurrent pipeline: all of it can slip out under the release
tag at the exact moment everyone has stopped watching.

**What it proves here:** the promotion (`reports/pushed-image-digest.txt`)
runs only after every evidence gate passed, fails closed naming both
digests on any mismatch, and is the only job allowed to create the
`<commit SHA>` tag — the published reference never exists before the gate.

## The ten-second version

No single gate is complicated. The discipline is: _every_ cheap attack has
a gate, every gate produces a file, every file is attached to the image
digest, and nothing is published until all of them pass. That is the whole
pipeline.
