#!/bin/sh
# GitHub adapter contract loader (provider plumbing, design D4 of the
# add-github-actions-check-pipeline change). GitLab injects a preparation's
# dotenv contract natively; GitHub's equivalent is $GITHUB_ENV: this loader
# appends the contract's single-line KEY=VALUE lines to that file verbatim —
# the platform parses the file as data — so the values become job variables
# for the steps that follow. The contract is never sourced, evaluated, or
# export-ed by shell logic, and the loader carries no gate flag, threshold, or
# verdict of its own (the execution wrappers consume the values quoted).
# Fail-closed: a missing contract, a line without '=', a malformed key, or a
# value spanning a line break aborts with nothing appended, naming what is
# wrong. Usage: .github/scripts/load-contract.sh <contract-file>.
set -eu

if [ "$#" -ne 1 ]; then
  echo "load-contract: usage: .github/scripts/load-contract.sh <contract-file>" >&2
  exit 1
fi

contract=$1
if [ ! -f "$contract" ]; then
  echo "load-contract: missing contract artifact: '$contract'" >&2
  exit 1
fi

if [ -z "${GITHUB_ENV:-}" ]; then
  echo "load-contract: GITHUB_ENV is not set: nowhere to load the contract into" >&2
  exit 1
fi

# Validate every line before anything is appended: a failed load must leave
# $GITHUB_ENV untouched. A line must be single-line KEY=VALUE data: a valid
# environment-variable name, an '=', then any single-line value. A line
# without '=' right after a valid pair is the previous key's value spanning a
# line break — the contract writer refuses those (ci/common/gates/contracts.py), so
# the loader refuses them too, naming the key.
payload=
key=
while IFS= read -r line || [ -n "$line" ]; do
  case $line in
    *=*) ;;
    *)
      if [ -n "$key" ]; then
        echo "load-contract: contract value for '$key' contains a line break: '$line'" >&2
      else
        echo "load-contract: contract line without '=': '$line'" >&2
      fi
      exit 1
      ;;
  esac
  case ${line%%=*} in
    '' | [0-9]* | *[!A-Za-z0-9_]*)
      echo "load-contract: malformed contract key in line: '$line'" >&2
      exit 1
      ;;
  esac
  payload="$payload$line
"
  key=${line%%=*}
done <"$contract"

# Data transport: append verbatim (printf '%s', no expansion of any kind).
printf '%s' "$payload" >>"$GITHUB_ENV"
