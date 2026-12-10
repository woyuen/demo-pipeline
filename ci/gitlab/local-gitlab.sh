#!/bin/sh
# GitLab local emulation entry (design D5 of the local-emulation change): a
# thin, policy-free execution wrapper in the run-*.sh family. It guards its
# prerequisites fail-closed (naming what is missing), reads the pinned
# emulation image from ci/common/tools/tool-images.env — the single source, no digest
# literal here — starts a throwaway registry on a loopback address, composes
# dummy registry credentials at run time, runs the pinned gitlab-ci-local
# emulator over the committed .gitlab-ci.yml with its ci/gitlab/ includes
# (job names passed through; none means every job), stops the registry on
# exit, and propagates the emulator's exit code. It holds no gate flag,
# threshold, or exit-code mapping of its own; a failing emulated job fails
# the entry. The adapter files and every run-*.sh wrapper stay byte for byte
# unchanged: the local run reaches ci/common/wrappers/run-docker-build.sh only through the
# emulator's scheduling of the adapter's own docker-build job.
# This is a manual developer command, never a hook step: the hooks keep
# running through ci/common/gates/local.py.
set -eu
# The repository root, resolved without external tools (a minimal PATH must
# not break the guards): cd is a shell builtin, and the name comes from pwd.
case "$0" in
  */*) root=${0%/*}/../.. ;;
  *) root=../.. ;;
esac
cd -- "$root" || { echo "local: cannot reach the repository root" >&2; exit 1; }
REPO_NAME=$(pwd -P)
REPO_NAME=${REPO_NAME##*/}

# Fail-closed guards, before anything runs (design D6): all lookups stay on
# PATH, so a missing tool is itself the failure being named.
if ! command -v gitlab-ci-local >/dev/null 2>&1; then
  echo "local: gitlab-ci-local is not resolvable (mise exec -- gitlab-ci-local --version pins and provisions it)" >&2
  exit 1
fi
if ! docker version >/dev/null 2>&1; then
  echo "local: the container runtime is not reachable ('docker version' failed); install or start docker" >&2
  exit 1
fi
TOOL_IMAGES_FILE=ci/common/tools/tool-images.env
LOCAL_REGISTRY_IMAGE=$(sed -n 's/^LOCAL_REGISTRY_IMAGE=//p' "$TOOL_IMAGES_FILE")
if [ -z "$LOCAL_REGISTRY_IMAGE" ]; then
  echo "local: $TOOL_IMAGES_FILE has no LOCAL_REGISTRY_IMAGE entry" >&2
  exit 1
fi

# The throwaway registry: pinned image, loopback address only, fixed
# container name. A failed start (the expected cause: the port is already
# in use) fails closed naming the port.
CONTAINER_NAME=demo-pipeline-local-registry
if ! docker run -d --rm --name "$CONTAINER_NAME" -p 127.0.0.1:5000:5000 "$LOCAL_REGISTRY_IMAGE" >/dev/null 2>&1; then
  echo "local: could not start the local registry on 127.0.0.1:5000 (is the port already in use?)" >&2
  exit 1
fi
started=1
stop_registry() {
  if [ "${started:-0}" = 1 ]; then
    docker rm -f "$CONTAINER_NAME" >/dev/null 2>&1 || true
  fi
}

# Dummy credentials, composed at run time and passed only into the emulated
# job environment: they appear in no committed file and address no registry
# outside the loopback interface.
LOCAL_REGISTRY_USER=local-ci
LOCAL_REGISTRY_PASSWORD=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')

# The emulator's state (the synced build and artifact directories) lives in
# the CI state home, not at the repository root.
STATE_DIR=ci/cache/gitlab-ci-local

# The emulated jobs receive the same registry variables the pipeline
# provides per job (design D4); ci/common/wrappers/run-docker-build.sh consumes them
# unchanged. --privileged is a measured local accommodation (first run
# 2026-12-08): buildah's user-namespace setup inside the emulator's job
# container is refused without it (unshare(CLONE_NEWUSER): Operation not
# permitted); the real runner's privilege configuration is a platform fact
# a local run never claims (design: structure, not platform). --network
# host is the same class of accommodation (measured next on the same run):
# the loopback registry is otherwise unreachable from the job container,
# whose own 127.0.0.1 is not the host's. The adapter declares no services,
# so no job depends on container networking.
#
# The registry is plain HTTP on the loopback interface; buildah refuses it
# by default (measured 2026-12-08: first https://127.0.0.1:5000 only got
# connection refused — the D4 open question). The wrapper generates an
# mounted read-only at /etc/containers/registries.conf in every emulated
# job. Measured in the pinned buildah image: the CONTAINERS_REGISTRIES_CONF
# / REGISTRIES_CONF environment overrides are NOT honored (debug shows the
# containers stack loading only /etc/containers/registries.conf and its .d
# fragments), so the mount — not a variable — is the mechanism, and it
# covers the build job's staging push the same way. The conf is a generated
# file in a host temporary directory — it appears in no committed file and
# outlives nothing.
REGISTRIES_CONF_PATH=$(mktemp)
trap 'stop_registry; rm -f "$REGISTRIES_CONF_PATH"' EXIT
# v2 format: the pinned skopeo's containers stack rejects v1 (measured
# 2026-12-08: "registries.conf must be in v2 format but is in v1"); the
# pinned buildah image accepts v2 the same way it accepted v1.
cat >"$REGISTRIES_CONF_PATH" <<'EOF'
[[registry]]
location = "127.0.0.1:5000"
insecure = true
EOF

rc=0
gitlab-ci-local \
  --privileged \
  --network host \
  --state-dir "$STATE_DIR" \
  --volume "$REGISTRIES_CONF_PATH:/etc/containers/registries.conf:ro" \
  --variable "CI_REGISTRY=127.0.0.1:5000" \
  --variable "CI_REGISTRY_IMAGE=127.0.0.1:5000/$REPO_NAME" \
  --variable "CI_REGISTRY_USER=$LOCAL_REGISTRY_USER" \
  --variable "CI_REGISTRY_PASSWORD=$LOCAL_REGISTRY_PASSWORD" \
  --variable "CI_REGISTRY_TLS_DISABLED=true" \
  "$@" || rc=$?
exit "$rc"
