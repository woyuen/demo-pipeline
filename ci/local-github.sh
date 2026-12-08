#!/bin/sh
# GitHub local emulation entry (design D5 of the local-emulation change): a
# thin, policy-free execution wrapper in the run-*.sh family. It guards its
# prerequisites fail-closed (naming what is missing), reads the pinned
# images from ci/tool-images.env — the single source, no digest literal
# here — seeds act's toolcache volume with a node for both libc worlds, and
# runs the pinned act emulator over the committed .github/workflows/*.yml,
# propagating act's exit code. It holds no gate flag, threshold, or
# exit-code mapping of its own; a failing emulated job fails the entry. The
# adapter files and every run-*.sh wrapper stay byte for byte unchanged.
# Measured on the first run (2026-12-08, act 0.2.99):
#   - The pinned runner image reaches act as its -P platform mapping for the
#     workflows' ubuntu-24.04 label; that mapping also suppresses act's
#     first-run default-image prompt, so no act configuration file is
#     needed (and none is created in $HOME).
#   - act auto-detects the docker daemon socket and bind-mounts it into
#     every emulated job by default (the workflows' fallback jobs run
#     docker on the runner through it); no socket flag is passed and the
#     socket is never disabled.
#   - act's JavaScript actions (actions/upload-artifact, actions/cache)
#     exec node inside the job container, and images without node fail
#     them with `exec: "node": executable file not found in $PATH` (act
#     issue #107). The CLI --container-options are ignored for jobs that
#     declare container: in the workflow (measured: the created job
#     container carries only the daemon-socket bind) — and every job of
#     this adapter declares its pinned image — so the binaries cannot be
#     bound in. Instead the persistent act-toolcache volume
#     (/opt/hostedtoolcache, empty until an act run creates it, not on the
#     emulated PATH — measured) is seeded: the glibc node extracted from
#     the pinned NODE_IMAGE, the musl node extracted from the pinned
#     ACT_NODE_IMAGE, and a generated launcher that execs whichever binary
#     the job container's libc can run. Each variant carries the shared
#     libraries node links but the job images may lack (measured:
#     python:3.13-slim has no libatomic, plain alpine has no libstdc++/
#     libgcc — node failed with `error while loading shared libraries`),
#     and the launcher points LD_LIBRARY_PATH at its variant's lib
#     directory. The emulated PATH is extended with --env to put the
#     launcher first. The extracted binaries live in a host temporary
#     directory that outlives nothing; only the seeded volume persists,
#     holding nothing but the node pair, their libs, and the launcher.
#   - act's --job flag takes exactly one job name (repeating it finds no
#     stages), so requested job names run as sequential act invocations,
#     stopping at the first failure and propagating its exit code. With no
#     argument, one invocation runs every job of both workflows. A job name
#     that exists in both workflows selects act's first match (measured:
#     `-j grype-db` runs the build.yml twin and silently skips the
#     check.yml one) — a fidelity divergence, documented in the README.
# No local registry is started: the GitHub workflows build no image — the
# package and secure stages are later changes — so nothing in them consumes
# one.
# Measured limitation (2026-12-08): act 0.2.99's embedded input validation
# fails the workflows' JavaScript steps (upload-artifact, cache,
# download-artifact) with `Input does not meet YAML 1.2 "Core Schema"
# specification: <input>` regardless of the values provided, and no act
# option bypasses it — so a full green GitHub run waits for an act fix
# (tracked in the change's proposal; the wrapper needs no change for it).
# The entry still proves its guards, the job selection, and act's exit
# code, and inspect the structure with `act --list` through it.
# This is a manual developer command, never a hook step: the hooks keep
# running through ci/gates/local.py.
set -eu
# The repository root, resolved without external tools (a minimal PATH must
# not break the guards): cd is a shell builtin, and the name comes from pwd.
case "$0" in
  */*) root=${0%/*}/.. ;;
  *) root=.. ;;
esac
cd -- "$root" || { echo "local: cannot reach the repository root" >&2; exit 1; }

# Fail-closed guards, before anything runs (design D6): all lookups stay on
# PATH, so a missing tool is itself the failure being named.
if ! command -v act >/dev/null 2>&1; then
  echo "local: act is not resolvable (mise exec -- act --version pins and provisions it)" >&2
  exit 1
fi
if ! docker version >/dev/null 2>&1; then
  echo "local: the container runtime is not reachable ('docker version' failed); install or start docker" >&2
  exit 1
fi
TOOL_IMAGES_FILE=ci/tool-images.env
ACT_RUNNER_IMAGE=$(sed -n 's/^ACT_RUNNER_IMAGE=//p' "$TOOL_IMAGES_FILE")
ACT_NODE_IMAGE=$(sed -n 's/^ACT_NODE_IMAGE=//p' "$TOOL_IMAGES_FILE")
NODE_IMAGE=$(sed -n 's/^NODE_IMAGE=//p' "$TOOL_IMAGES_FILE")
for entry in ACT_RUNNER_IMAGE ACT_NODE_IMAGE NODE_IMAGE; do
  eval "value=\$$entry"
  if [ -z "$value" ]; then
    echo "local: $TOOL_IMAGES_FILE has no $entry entry" >&2
    exit 1
  fi
done

# Node for both libc worlds, extracted from the pinned images into a host
# temporary directory (see the measured facts above). Each variant carries
# the shared libraries node links but the target job images may lack
# (measured: python:3.13-slim has no libatomic, plain alpine has no
# libstdc++/libgcc — node failed with `error while loading shared
# libraries`); the launcher points LD_LIBRARY_PATH at its variant's lib
# directory. A failed extraction fails closed naming the image it came
# from.
NODE_DIR=$(mktemp -d)
trap 'rm -rf "$NODE_DIR"' EXIT
copy_lib() {
  # $1 = container, $2 = library name, $3 = destination file. The library
  # directory differs per base image, so both layouts are tried.
  for dir in /usr/lib /lib/x86_64-linux-gnu; do
    if docker cp -L "act-node-extract:$dir/$2" "$3" 2>/dev/null; then
      return 0
    fi
  done
  return 1
}
extract_node() {
  # $1 = pinned image, $2 = destination directory under NODE_DIR.
  docker rm -f act-node-extract >/dev/null 2>&1 || true
  if ! docker create --name act-node-extract "$1" >/dev/null 2>&1; then
    echo "local: could not extract node: $1 does not resolve (is the pinned image pullable?)" >&2
    exit 1
  fi
  mkdir -p "$2/libs"
  if ! docker cp -L act-node-extract:/usr/local/bin/node "$2/node"; then
    echo "local: could not extract /usr/local/bin/node from $1" >&2
    exit 1
  fi
  for lib in libatomic.so.1 libstdc++.so.6 libgcc_s.so.1; do
    if ! copy_lib act-node-extract "$lib" "$2/libs/$lib"; then
      echo "local: could not extract $lib from $1" >&2
      exit 1
    fi
  done
  docker rm -f act-node-extract >/dev/null 2>&1 || true
}
extract_node "$NODE_IMAGE" "$NODE_DIR/glibc"
extract_node "$ACT_NODE_IMAGE" "$NODE_DIR/musl"
# The launcher execs whichever variant the job container's libc can run: a
# glibc container refuses the musl binary and the other way around.
cat >"$NODE_DIR/node" <<'EOF'
#!/bin/sh
export LD_LIBRARY_PATH=/opt/hostedtoolcache/act-node/musl/libs
if /opt/hostedtoolcache/act-node/musl/node -p 1 >/dev/null 2>&1; then
  exec /opt/hostedtoolcache/act-node/musl/node "$@"
fi
export LD_LIBRARY_PATH=/opt/hostedtoolcache/act-node/glibc/libs
exec /opt/hostedtoolcache/act-node/glibc/node "$@"
EOF
chmod 0755 "$NODE_DIR/node"

# Seed act's persistent toolcache volume (only our namespaced files; the
# helper runs the pinned alpine node image and copies bytes, never executes
# the extracted binaries).
docker volume create act-toolcache >/dev/null 2>&1 || true
if ! docker run --rm \
  --volume act-toolcache:/tc \
  --volume "$NODE_DIR:/src:ro" \
  --entrypoint sh \
  "$ACT_NODE_IMAGE" \
  -c 'mkdir -p /tc/act-node && cp -r /src/glibc /src/musl /tc/act-node/ && cp /src/node /tc/node && chmod -R 0755 /tc/act-node /tc/node'; then
  echo "local: could not seed the act toolcache volume with the extracted node" >&2
  exit 1
fi

# The emulated PATH puts the seeded launcher first; the rest is the union
# of the image defaults (every job image resolves its tools from
# /usr/local/bin, /usr/bin and /bin).
LOCAL_JOB_PATH="/opt/hostedtoolcache:/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin"

# Measured accommodation (2026-12-08): the real Actions runner materializes
# an action's action.yml defaults for inputs the workflow leaves unset; act
# does not, so those inputs reach the action as empty strings and its
# strict boolean validation rejects them (first failure: upload-artifact's
# include-hidden-files). The wrapper supplies the boolean defaults of the
# pinned actions (the exact refs the workflows use) — act-only values,
# matching what the runner would pass. A new pinned action with another
# strict input will need its default added here (documented in the
# README).
run_act() {
  # $@ = the trailing job selection (or nothing for every job).
  act -P "ubuntu-24.04=$ACT_RUNNER_IMAGE" \
    --env "PATH=$LOCAL_JOB_PATH" \
    --env "INPUT_INCLUDE-HIDDEN-FILES=false" \
    --env "INPUT_OVERWRITE=false" \
    --env "INPUT_ARCHIVE=true" \
    --env "INPUT_MERGE-MULTIPLE=false" \
    --env "INPUT_SKIP-DECOMPRESS=false" \
    --env "INPUT_FAIL-ON-CACHE-MISS=false" \
    --env "INPUT_LOOKUP-ONLY=false" \
    --env "INPUT_SAVE-ALWAYS=false" \
    "$@"
}

rc=0
if [ "$#" -gt 0 ]; then
  for job in "$@"; do
    run_act -j "$job" || {
      rc=$?
      break
    }
  done
else
  run_act || rc=$?
fi
exit "$rc"
