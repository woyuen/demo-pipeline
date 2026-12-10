"""The adapter governance gate (design D2 of harden-pipeline-isolation):
nothing executes in the GitHub adapter that was not explicitly authorized.

Validates the committed GitHub workflow files against two committed data
files:

- the **action allowlist** (`action-allowlist.list`) — the SHA-pinned
  platform actions and the local composite glob (`./.github/actions/*`).
  Any other `uses:` reference fails, named with its file and reference,
  even when it carries a full commit SHA: pinned is not authorized, the
  allowlist is the decision and the pin is the integrity.
- the **grants map** (`job-grants.map`) — the job name to the exact token
  scope set. Workflow-level permissions must be the empty map (`{}`) —
  nothing is inherited — and every job must declare exactly its map
  entry. A job with no permissions block, or a grant outside the map,
  fails, naming the file, the job, and the reason.

The gate has no report-only outcome: every failure blocks, both in the
pipeline (a check-stage job on both adapters) and in the commit (the
local gate entry chains the same validation, gates.local).

The workflows are parsed with a stdlib-only YAML subset parser — the
pinned Python image ships no YAML library, so the gate depends on
nothing beyond the standard library (the check_digests pattern). The
parser understands the mapping/sequence/scalar subset the workflows use
(flow maps and lists, quoted scalars, block scalars) and fails closed on
anything it cannot parse confidently, naming the line.

Fails closed: a missing workflow file, a missing or malformed data file,
or any non-conforming workflow is an error, never a warning, and every
error names what is wrong. Paths can be overridden for testing via
GOVERNANCE_WORKFLOW_FILES (os.pathsep-joined), GOVERNANCE_ALLOWLIST_FILE,
and GOVERNANCE_GRANTS_FILE.
"""

import fnmatch
import os
import re
import sys
from pathlib import Path

SCOPE_SHAPE = re.compile(r"^[a-z_]+:(read|write)$")


class GovernanceError(Exception):
    """A fail-closed condition: missing files, malformed data, a line the
    parser cannot interpret confidently. Every error names what is wrong."""


# --- the committed inputs ------------------------------------------------------

WORKFLOW_FILES = (
    ".github/workflows/ci.yml",
    ".github/workflows/analysis.yml",
    ".github/workflows/supply-chain.yml",
)
ALLOWLIST_FILE = "ci/common/gates/action-allowlist.list"
GRANTS_FILE = "ci/common/gates/job-grants.map"


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _workflow_paths() -> list[Path]:
    """The validated workflow set: the committed files, or the
    os.pathsep-joined override the fixture tests use."""
    override = os.environ.get("GOVERNANCE_WORKFLOW_FILES")
    if override:
        return [Path(part) for part in override.split(os.pathsep) if part]
    root = _repo_root()
    return [root / path for path in WORKFLOW_FILES]


def _allowlist_path() -> Path:
    override = os.environ.get("GOVERNANCE_ALLOWLIST_FILE")
    if override:
        return Path(override)
    return _repo_root() / ALLOWLIST_FILE


def _grants_path() -> Path:
    override = os.environ.get("GOVERNANCE_GRANTS_FILE")
    if override:
        return Path(override)
    return _repo_root() / GRANTS_FILE


def load_allowlist(path: Path) -> list[str]:
    """The committed action allowlist: one reference per line, comments
    with `#`. A missing file, an empty list, or a blank entry is an
    error — the decision may never be empty."""
    if not path.is_file():
        raise GovernanceError(f"missing allowlist file: {path}")
    entries: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        entries.append(line)
    if not entries:
        raise GovernanceError(f"no allowlist entries in {path}")
    return entries


def load_grants(path: Path) -> dict[str, dict[str, str]]:
    """The committed grants map: one `job = scope:access,scope:access`
    entry per line, comments with `#`. A missing file, a malformed line,
    a malformed scope, or an empty map is an error."""
    if not path.is_file():
        raise GovernanceError(f"missing grants file: {path}")
    grants: dict[str, dict[str, str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        job, sep, scopes = line.partition("=")
        if not sep or not job.strip() or not scopes.strip():
            raise GovernanceError(f"malformed grants entry in {path}: '{line}'")
        parsed: dict[str, str] = {}
        for token in scopes.split(","):
            token = token.strip()
            if not SCOPE_SHAPE.fullmatch(token):
                raise GovernanceError(f"malformed grants entry in {path}: '{line}'")
            scope, _, access = token.partition(":")
            parsed[scope] = access
        grants[job.strip()] = parsed
    if not grants:
        raise GovernanceError(f"no grants entries in {path}")
    return grants


# --- the stdlib-only YAML subset parser ----------------------------------------

_BLOCK_SCALAR = re.compile(r"^[|>][0-9]*[-+]?$")


def _strip_quotes(token: str) -> str:
    token = token.strip()
    if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
        return token[1:-1]
    return token


def _parse_scalar(token: str):
    """A flow value: the empty flow map/list, a flow list, or a quoted or
    bare scalar. Values stay strings — the gate compares text."""
    token = token.strip()
    if token == "{}":
        return {}
    if token == "[]":
        return []
    if token.startswith("[") and token.endswith("]"):
        inner = token[1:-1].strip()
        if not inner:
            return []
        return [_strip_quotes(item) for item in inner.split(",")]
    return _strip_quotes(token)


class _Line:
    """One significant line: its indentation and content, comments and
    blank lines already dropped."""

    __slots__ = ("content", "indent")

    def __init__(self, indent: int, content: str) -> None:
        self.indent = indent
        self.content = content


def _significant(text: str) -> list[_Line]:
    lines: list[_Line] = []
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(_Line(len(raw) - len(raw.lstrip(" ")), stripped))
    return lines


def _parse_block(lines: list[_Line], index: int, indent: int):
    """The block starting at `index`: a mapping or a sequence at `indent`.
    Returns (value, next index)."""
    if index >= len(lines) or lines[index].indent < indent:
        return None, index
    if lines[index].indent > indent:
        raise GovernanceError(
            f"cannot parse line '{lines[index].content}' (unexpected indentation)"
        )
    if lines[index].content.startswith("- "):
        return _parse_sequence(lines, index, indent)
    return _parse_mapping(lines, index, indent)


def _parse_mapping(lines: list[_Line], index: int, indent: int):
    result: dict = {}
    while index < len(lines):
        line = lines[index]
        if line.indent < indent:
            break
        if line.indent > indent:
            raise GovernanceError(
                f"cannot parse line '{line.content}' (unexpected indentation)"
            )
        if line.content.startswith("- "):
            break
        key, sep, rest = line.content.partition(":")
        if not sep:
            raise GovernanceError(f"cannot parse line '{line.content}' (no key separator)")
        key = _strip_quotes(key)
        rest = rest.strip()
        if rest == "":
            index += 1
            if (
                index < len(lines)
                and lines[index].indent >= indent
                and (lines[index].indent > indent or lines[index].content.startswith("- "))
            ):
                value, index = _parse_block(lines, index, lines[index].indent)
            else:
                value = None
        elif _BLOCK_SCALAR.fullmatch(rest):
            # A block scalar (|, >-, ...): the deeper lines are its value.
            index += 1
            body: list[str] = []
            while index < len(lines) and lines[index].indent > indent:
                body.append(lines[index].content)
                index += 1
            value = "\n".join(body)
        else:
            value = _parse_scalar(rest)
            index += 1
        result[key] = value
    return result, index


def _parse_sequence(lines: list[_Line], index: int, indent: int):
    result: list = []
    while index < len(lines) and lines[index].indent == indent:
        line = lines[index]
        if line.content == "-":
            index += 1
            if index < len(lines) and lines[index].indent > indent:
                value, index = _parse_block(lines, index, lines[index].indent)
            else:
                value = None
            result.append(value)
            continue
        if not line.content.startswith("- "):
            break
        rest = line.content[2:].strip()
        if ":" in rest and not _is_flow_or_quoted(rest):
            # A mapping item: its first entry rides the dash line, the
            # remaining entries sit at the item's indent (indent + 2).
            key, _, tail = rest.partition(":")
            item: dict = {}
            tail = tail.strip()
            if tail == "":
                item_index = index + 1
                if item_index < len(lines) and lines[item_index].indent > indent:
                    value, item_index = _parse_block(
                        lines, item_index, lines[item_index].indent
                    )
                else:
                    value = None
                item[_strip_quotes(key)] = value
                index = item_index
            else:
                item[_strip_quotes(key)] = _parse_scalar(tail)
                index += 1
            body, index = _parse_mapping(lines, index, indent + 2)
            item.update(body)
            result.append(item)
        else:
            result.append(_parse_scalar(rest))
            index += 1
    return result, index


def _is_flow_or_quoted(token: str) -> bool:
    """True when the token after `- ` is a scalar, not a mapping entry:
    a quoted string, a flow map/list, or a `${{ ... }}` expression."""
    token = token.strip()
    if token.startswith(("{", "[", "'", '"')):
        return True
    # `${{ github.x }}` carries `:` inside the expression braces.
    return bool(token.startswith("${{"))


def parse(text: str) -> dict:
    """The workflow document: mappings, sequences, flow collections,
    quoted and block scalars. Anything else fails closed, naming the
    offending line."""
    lines = _significant(text)
    if not lines:
        raise GovernanceError("empty document")
    value, index = _parse_block(lines, 0, lines[0].indent)
    if index != len(lines):
        raise GovernanceError(
            f"cannot parse line '{lines[index].content}' (unexpected indentation)"
        )
    if not isinstance(value, dict):
        raise GovernanceError("the document is not a mapping")
    return value


# --- the validation ------------------------------------------------------------


def _collect_uses(node) -> list[str]:
    """Every `uses:` value in the document, wherever it nests."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "uses" and isinstance(value, str):
                found.append(value)
            found.extend(_collect_uses(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(_collect_uses(item))
    return found


def _uses_defects(name: str, doc: dict, allowlist: list[str], repo_root: Path) -> list[str]:
    defects: list[str] = []
    for reference in _collect_uses(doc):
        if reference.startswith("./.github/workflows/"):
            # The reusable-workflow composition (the caller's two call
            # jobs): not an action reference — the wiring suite's
            # composition check owns these two references.
            continue
        if any(fnmatch.fnmatch(reference, entry) for entry in allowlist):
            if reference.startswith("./") and not (repo_root / reference).is_dir():
                defects.append(
                    f"{name}: action '{reference}' references no local action directory"
                )
            continue
        defects.append(
            f"{name}: action '{reference}' is not in the committed allowlist"
            f" ({ALLOWLIST_FILE})"
        )
    return defects


def _format_scopes(scopes: dict[str, str]) -> str:
    return ", ".join(f"{scope}: {access}" for scope, access in scopes.items())


def _posture_defects(name: str, doc: dict, grants: dict[str, dict[str, str]]) -> list[str]:
    defects: list[str] = []
    if doc.get("permissions") is None:
        defects.append(
            f"{name}: declares no workflow-level permissions block"
            " (nothing is inherited: the default must be the empty map)"
        )
    else:
        level = doc["permissions"]
        if level != {}:
            defects.append(
                f"{name}: workflow-level permissions are {_format_scopes(level)},"
                " the committed posture is the empty map ({}: nothing inherited)"
            )
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        defects.append(f"{name}: declares no jobs")
        return defects
    for job_name, job in jobs.items():
        if not isinstance(job, dict):
            defects.append(f"{name}: job '{job_name}' is not a mapping")
            continue
        if job.get("permissions") is None:
            defects.append(
                f"{name}: job '{job_name}' declares no permissions block"
                " — an added job starts from a zero-scope token, never an inherited one"
            )
            continue
        expected = grants.get(job_name)
        if expected is None:
            defects.append(
                f"{name}: job '{job_name}' has no entry in the committed grants map"
                f" ({GRANTS_FILE})"
            )
            continue
        granted = job["permissions"]
        if granted != expected:
            offending = _format_scopes(
                {scope: access for scope, access in granted.items() if expected.get(scope) != access}
            )
            defects.append(
                f"{name}: job '{job_name}' grants {_format_scopes(granted)},"
                f" the grants map grants {_format_scopes(expected)}"
                f" (offending scope: {offending})"
            )
    return defects


def validate(
    workflows: list[tuple[str, dict]],
    allowlist: list[str],
    grants: dict[str, dict[str, str]],
    repo_root: Path,
) -> list[str]:
    """Every defect in the workflow set, each naming the file, the job or
    reference, and the reason."""
    defects: list[str] = []
    declared: set[str] = set()
    for name, doc in workflows:
        declared |= set((doc.get("jobs") or {}).keys())
        defects.extend(_uses_defects(name, doc, allowlist, repo_root))
        defects.extend(_posture_defects(name, doc, grants))
    for job_name in sorted(set(grants) - declared):
        defects.append(
            f"the grants map names job '{job_name}' which no workflow file declares"
        )
    return defects


def main() -> int:
    """Run the gate; return 0 when every workflow conforms, else 1."""
    repo_root = _repo_root()
    try:
        allowlist = load_allowlist(_allowlist_path())
        grants = load_grants(_grants_path())
        workflows: list[tuple[str, dict]] = []
        for path in _workflow_paths():
            if not path.is_file():
                raise GovernanceError(f"missing workflow file: {path}")
            try:
                workflows.append((path.name, parse(path.read_text(encoding="utf-8"))))
            except GovernanceError as error:
                raise GovernanceError(f"{path}: {error}") from error
    except GovernanceError as error:
        print(f"adapter governance check failed: {error}", file=sys.stderr)
        return 1
    defects = validate(workflows, allowlist, grants, repo_root)
    if defects:
        for defect in defects:
            print(defect, file=sys.stderr)
        print(
            "adapter governance check failed: every action must be a committed"
            " allowlist entry and every job its exact grants-map entry",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
