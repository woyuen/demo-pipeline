#!/bin/sh
# Shared setup for the shell-script specs under spec/.
set -eu

# REPO_ROOT is the project root shellspec was started in.
REPO_ROOT="${SHELLSPEC_PROJECT_ROOT:-$(pwd)}"
export REPO_ROOT
