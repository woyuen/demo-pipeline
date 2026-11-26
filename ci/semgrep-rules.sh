#!/bin/sh
# Downloads the Semgrep rule groups named in ci/semgrep-rules.list from the
# official semgrep-rules repository into a shared developer/CI cache under
# .semgrep-cache/ (gitignored), then filters them into ONE rule set: every
# security-category rule matching the stack technologies, whatever its
# severity — the blocking decision is the gate's --error option, never the
# config. Prints the path of the filtered rules.json; progress and failures
# go to stderr. Fails closed, naming the prerequisite.
# A floating pin (empty SHA) is refreshed at most every 3 days; a pinned SHA
# is used until the operator bumps it.
set -eu

REPO_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
. "$REPO_ROOT/ci/lib.sh"
. "$REPO_ROOT/ci/semgrep-rules.list"

require_cmd curl
require_cmd tar
require_cmd sha256sum
require_cmd python3

TTL_DAYS=3
CACHE_ROOT=$REPO_ROOT/.semgrep-cache/semgrep-rules
mkdir -p "$CACHE_ROOT"

if [ -n "$SEMGREP_RULES_SHA" ]; then
  sha=$SEMGREP_RULES_SHA
  version=pinned
else
  stamp=$CACHE_ROOT/latest.sha
  fresh=false
  if [ -f "$stamp" ]; then
    age=$(( $(date +%s) - $(stat -c %Y "$stamp") ))
    [ "$age" -lt $(( TTL_DAYS * 86400 )) ] && fresh=true
  fi
  if [ "$fresh" = true ]; then
    sha=$(cat "$stamp")
    version=cached
  else
    meta=$(curl -fsSL "https://api.github.com/repos/semgrep/semgrep-rules/commits/main") || {
      echo "rules: unreachable rules source (api.github.com) and no fresh cache" >&2
      exit 1
    }
    # python3 instead of jq: it is the one interpreter guaranteed present in
    # the official semgrep image, locally and in CI.
    sha=$(printf '%s' "$meta" | python3 -c 'import json, sys; print(json.load(sys.stdin)["sha"])')
    version=$(printf '%s' "$meta" | python3 -c 'import json, sys; print(json.load(sys.stdin)["commit"]["committer"]["date"])')
    printf '%s\n' "$sha" >"$stamp"
    echo "rules: resolved default branch to $sha ($version)" >&2
  fi
fi

cache=$CACHE_ROOT/$sha
rules_json=$cache/rules.json
# A cache entry from the earlier two-set layout lacks rules.json: rebuild it.
if [ -f "$cache/.ok" ] && [ -f "$rules_json" ]; then
  printf '%s\n' "$rules_json"
  exit 0
fi

tarball=$CACHE_ROOT/$sha.tar.gz
tmp_tar=$CACHE_ROOT/download.tar.gz
curl -fsSL -o "$tmp_tar" "$SEMGREP_RULES_REPO/archive/$sha.tar.gz" || {
  echo "rules: unreachable rules source ($SEMGREP_RULES_REPO) for $sha" >&2
  exit 1
}
digest=$(sha256sum "$tmp_tar" | cut -d' ' -f1)

rm -rf "$cache"
mkdir -p "$cache"
for group in $SEMGREP_RULES_GROUPS; do
  tar -xzf "$tmp_tar" -C "$cache" --strip-components=1 "semgrep-rules-$sha/$group"
  [ -d "$cache/$group" ] || {
    echo "rules: group '$group' not found in $sha" >&2
    exit 1
  }
done
rm -f "$tmp_tar"

if ! python3 - "$cache" "$SEMGREP_RULES_TECHNOLOGIES" <<'PYEOF'
import json
import sys
from pathlib import Path

import yaml

cache = Path(sys.argv[1])
allowed = {t.strip() for t in sys.argv[2].replace(",", " ").split() if t.strip()}
groups = [p for p in cache.iterdir() if p.is_dir()]
rules, seen_ids = [], set()
total = 0
for group in groups:
    for src in sorted(group.rglob("*.y*ml")):
        try:
            data = yaml.safe_load(src.read_text())
        except yaml.YAMLError as error:
            print(f"rules: skipping unparsable {src}: {error}", file=sys.stderr)
            continue
        if not isinstance(data, dict) or not data.get("rules"):
            continue
        for rule in data["rules"]:
            total += 1
            meta = rule.get("metadata") or {}
            technology = meta.get("technology") or []
            if isinstance(technology, str):
                technology = [technology]
            tech_ok = not technology or bool(set(map(str, technology)) & allowed)
            if not tech_ok or meta.get("category") != "security":
                # Non-security rules (dockerfile quality lint, correctness,
                # the rules repository's own example fixtures) stay out of a
                # security gate entirely.
                continue
            # The repository ships different patterns under the same rule id
            # (e.g. jose vs jsonwebtoken variants); semgrep would silently
            # drop duplicates, so disambiguate deterministically.
            rule_id = rule["id"]
            if rule_id in seen_ids:
                suffix = 2
                while f"{rule_id}.{suffix}" in seen_ids:
                    suffix += 1
                rule_id = f"{rule_id}.{suffix}"
            seen_ids.add(rule_id)
            rule["id"] = rule_id
            rules.append(rule)

# JSON loads far faster than YAML inside semgrep; one merged file keeps the
# scan to a single --config argument, identical in every mode.
out = cache / "rules.json"
out.write_text(json.dumps({"rules": rules}, separators=(",", ":")))

print(f"rules: filtered {total} rules -> {len(rules)} (JSON)", file=sys.stderr)
if not rules:
    print("rules: no rule matched; adjust groups/technologies", file=sys.stderr)
    sys.exit(1)
PYEOF
then
  echo "rules: cannot build the rule set (python3 filter failed; is PyYAML installed?)" >&2
  exit 1
fi

{
  echo "sha=$sha"
  echo "version=$version"
  echo "tarball_sha256=$digest"
  echo "groups=$SEMGREP_RULES_GROUPS"
  echo "technologies=$SEMGREP_RULES_TECHNOLOGIES"
  echo "fetched=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} >"$cache/.ok"
printf '%s\n' "$rules_json"
