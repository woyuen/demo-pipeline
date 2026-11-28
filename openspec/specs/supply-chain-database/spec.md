# supply-chain-database Specification

## Purpose

Keeps the vulnerability database the SBOM and VEX evidence is matched against
available to every pipeline without letting a matcher download a database
itself, so the supply-chain evidence is produced against a known, cached
database and a missing or stale one fails the pipeline instead of passing as
clean.

## Requirements

### Requirement: Grype database is prefetched once and cached for 18 hours
The pipeline SHALL run a Grype database prefetch job ahead of the supply-chain
step that downloads the Grype vulnerability database and caches the result for
at most 18 hours, so the database is downloaded only when the cache entry is
older than that window or missing. The prefetch SHALL write a stamp recording
when it downloaded and SHALL remove or rewrite that stamp only after a
successful download. The job SHALL apply no severity threshold of its own: it
only makes the database available.

#### Scenario: Fresh cache skips the download
- **WHEN** the prefetch job runs and a cache entry younger than 18 hours exists
- **THEN** it reuses the cached database and performs no download

#### Scenario: Stale or missing cache downloads
- **WHEN** the prefetch job runs with no cache entry, or an entry older than 18 hours
- **THEN** it downloads the database and refreshes the cache and its stamp

#### Scenario: Download failure leaves no fresh stamp
- **WHEN** the download fails
- **THEN** the prefetch job exits non-zero, no new stamp is written, and the next run retries instead of reusing a failed state

#### Scenario: Prefetch applies no threshold
- **WHEN** the prefetch job is inspected
- **THEN** it carries no severity or blocking rule and only reports whether the database is available

### Requirement: The matcher consumes the prefetched cache and never downloads
The supply-chain step's vulnerability matcher SHALL consume the database
prefetched by the separate job, from the same shared cache location, and SHALL
disable its own database download. A matcher run that starts without a
prefetched database SHALL fail closed, naming the missing database, rather
than downloading one itself.

#### Scenario: Matcher reads the prefetched cache
- **WHEN** the matcher runs after the prefetch job succeeded
- **THEN** it reads the database from the prefetched cache location and performs no download

#### Scenario: Missing database fails closed
- **WHEN** the matcher starts with no prefetched database in its cache location
- **THEN** the supply-chain step exits non-zero, names the missing database, and writes no VEX artifact claimed as complete

#### Scenario: The prefetch job runs before the matcher
- **WHEN** the pipeline is inspected
- **THEN** the supply-chain job declares a dependency on the completed prefetch job, so a failed prefetch prevents the matcher from starting

#### Scenario: One shared cache key
- **WHEN** the prefetch job and the supply-chain job are inspected
- **THEN** the prefetch job pushes and the supply-chain job pulls the same cache key, and the supply-chain job pulls it without pushing
