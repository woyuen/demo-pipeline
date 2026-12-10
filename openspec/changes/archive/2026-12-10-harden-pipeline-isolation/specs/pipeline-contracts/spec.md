# Spec Delta

## ADDED Requirements

### Requirement: Offline-capable gates execute network-isolated
A gate whose tool needs no network once its inputs are local — the secret
scan, the configuration scan, the static analysis, the dependency scan, the
repository CBOM pass, the CBOM merge validation, the VEX matcher — SHALL
execute its tool with network access disabled, through the provider's own
mechanism: the inner invocation's network on GitHub, the job container's
network mode on GitLab. A gate whose tool is networked by design — the
vulnerability-database prefetch, the image build, the SBOM catalogue and the
image CBOM pull, the signing push, the promotion copy — is excluded and
documented. Where a provider's hosting form cannot isolate a gate without
new prefetch machinery (GitLab's installer-chained job containers), the gate
is a committed residual on that provider: a committed data file names the
isolated set and the residual set per provider, and the wiring suites assert
both. The isolation blocks in both directions: an isolated-set invocation
missing its isolation flag fails the wiring suites, and an isolated
invocation that attempts an outbound connection fails its job. Provision
steps that must fetch (tool installers, the rule set, the database) keep
their network in a separate step from the isolated scan.

#### Scenario: Offline pass
- **WHEN** every gate of the committed isolated set runs on a change with no finding
- **THEN** each gate exits 0 with the tool's network disabled — its inputs are local (the checkout, the prefetched rule set, the run's database artifact)

#### Scenario: Isolation is asserted offline
- **WHEN** the wiring suites parse the adapters
- **THEN** every isolated-set invocation carries its provider's isolation flag, and a deliberately bad sample — an isolated-set invocation missing the flag — fails the suite naming the gate

#### Scenario: The isolation bites
- **WHEN** a deliberately networked command runs inside an isolated invocation (the bad sample)
- **THEN** it exits non-zero — the isolated tool cannot reach any host

#### Scenario: The residual is committed data, not silence
- **WHEN** a provider's hosting form cannot isolate a gate's invocation without new prefetch machinery
- **THEN** the gate appears in that provider's committed residual set with its reason, and the wiring suites assert the entry exists

#### Scenario: Provision keeps its network
- **WHEN** a gate's tool must be fetched or its inputs refreshed (a tool release, the rule set, the database)
- **THEN** the fetch happens in a separate provision step, and the scan invocation that follows is network-isolated
