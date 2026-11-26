# Spec Delta

## ADDED Requirements

### Requirement: Secret scan scope comes from one committed ignore file
The secret scan SHALL read its excluded paths from a single committed ignore
file at the repository root (`<entry>` per line, `#` comments and blank lines
allowed) and SHALL NOT carry exclusion patterns of its own. The same excludes
SHALL apply in the worktree scan and in the staged-content scan.

#### Scenario: Ignore file with comments parses into exclusions
- **WHEN** the ignore file contains comment lines, blank lines, and path entries
- **THEN** only the non-empty path entries become exclusions and the scan runs on the rest of the tree

#### Scenario: Staged scan uses the same excludes
- **WHEN** the secret scan runs over staged content with the ignore file present
- **THEN** it excludes the same paths as the worktree scan

### Requirement: Tooling and generated paths never reach the secret scan
Paths that no project author writes SHALL be excluded from the secret scan:
version-control internals written by the platform or the user, generated output
directories, tool caches, dependency trees, and build artifacts. A credential
placed in such a path by the environment SHALL NOT block the gate.

#### Scenario: CI clone credential does not block
- **WHEN** the secret scan runs on a checkout whose version-control configuration holds a platform-injected clone credential
- **THEN** the scan exits 0 and the report contains no finding for that path

#### Scenario: Scanner output is not rescanned
- **WHEN** the secret scan writes its report into its own output directory
- **THEN** the report is not read back as scan input and produces no findings

#### Scenario: Rule-cache fixtures are not findings
- **WHEN** a tool cache under the repository contains files whose content matches secret rules
- **THEN** the scan exits 0 without reporting them

#### Scenario: A real secret outside the excluded paths still blocks
- **WHEN** the ignore file is present and a file outside the excluded paths contains a string matching a pinned secret rule
- **THEN** the scan exits non-zero and the report names that file and rule

### Requirement: Missing ignore file fails closed
The secret scan SHALL fail with a non-zero exit and a message naming the ignore
file when the file is absent, instead of scanning the checkout unfiltered.

#### Scenario: Absent ignore file blocks the gate
- **WHEN** the secret scan runs and the ignore file does not exist
- **THEN** it exits non-zero, names the missing file, and writes no clean verdict

#### Scenario: Empty ignore file blocks the gate
- **WHEN** the ignore file contains only comments and blank lines
- **THEN** it exits non-zero and names the file rather than passing with no excludes
