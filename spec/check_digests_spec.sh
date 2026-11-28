#!/bin/sh
# Hermetic specs for the digest guard (ci/check-digests.sh): it proves that the
# pinned image file and the Dockerfile base images are immutable tag@sha256
# identities, and rejects a bare tag. The pipeline's own `image:` lines are
# covered by the Semgrep rule (ci/semgrep/pipeline-images.yml), not here.

. "$SHELLSPEC_PROJECT_ROOT/spec/spec_helper.sh"

DIGEST="@sha256:$(printf 'a%.0s' $(seq 1 64))"
GUARD="$REPO_ROOT/ci/check-digests.sh"

write_valid_tool_images() {
  cat >"$1" <<EOF
NODE_IMAGE=node:26.13.1-bookworm-slim$DIGEST
SEMGREP_IMAGE=semgrep/semgrep:1.187.0$DIGEST
KINGFISHER_IMAGE=ghcr.io/mongodb/kingfisher:2.6.0$DIGEST
TRIVY_IMAGE=aquasec/trivy:0.76.2$DIGEST
BUILDAH_IMAGE=quay.io/buildah/stable:v1.41.5$DIGEST
ALPINE_IMAGE=alpine:3.24.2$DIGEST
EOF
}

# write_tool_images_without NAME: a valid fixture minus one required entry.
write_tool_images_without() {
  write_valid_tool_images "$TOOL_IMAGES"
  grep -v "^$1=" "$TOOL_IMAGES" >"$TOOL_IMAGES.filtered"
  mv "$TOOL_IMAGES.filtered" "$TOOL_IMAGES"
}

# append_tool_image ENTRY: a valid fixture plus one extra (bad) entry.
append_tool_image() {
  write_valid_tool_images "$TOOL_IMAGES"
  printf '%s\n' "$1" >>"$TOOL_IMAGES"
}

write_valid_dockerfile() {
  cat >"$1" <<EOF
ARG NODE_BUILD_IMAGE=node:26.13.1$DIGEST
FROM \${NODE_BUILD_IMAGE} AS build
FROM gcr.io/distroless/nodejs26:nonroot$DIGEST
EOF
}

Describe 'ci/check-digests.sh'
  BeforeEach 'FIXTURES="$SHELLSPEC_TMPBASE/fixtures"; mkdir -p "$FIXTURES"
    TOOL_IMAGES="$FIXTURES/tool-images.env"; DOCKERFILE="$FIXTURES/Dockerfile"
    write_valid_tool_images "$TOOL_IMAGES"; write_valid_dockerfile "$DOCKERFILE"'

  It 'passes when tool images and Dockerfile are pinned'
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be success
  End

  It 'rejects a bare tag in the pinned image file'
    printf 'NODE_IMAGE=node:26.13.1-bookworm-slim\n' >"$TOOL_IMAGES"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "NODE_IMAGE"
  End

  It 'rejects a bare tag in a Dockerfile FROM line'
    printf 'FROM node:26.13.1 AS build\n' >"$DOCKERFILE"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "Dockerfile"
  End

  It 'rejects a missing required entry'
    printf 'SEMGREP_IMAGE=semgrep/semgrep:1.187.0%s\n' "$DIGEST" >"$TOOL_IMAGES"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "missing pinned image entry"
  End

  It 'rejects a missing BUILDAH_IMAGE entry'
    printf 'NODE_IMAGE=node:26.13.1-bookworm-slim%s\nSEMGREP_IMAGE=semgrep/semgrep:1.187.0%s\nKINGFISHER_IMAGE=ghcr.io/mongodb/kingfisher:2.6.0%s\nTRIVY_IMAGE=aquasec/trivy:0.76.2%s\n' "$DIGEST" "$DIGEST" "$DIGEST" "$DIGEST" >"$TOOL_IMAGES"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "BUILDAH_IMAGE"
  End

  It 'rejects a bare-tag BUILDAH_IMAGE entry'
    printf 'BUILDAH_IMAGE=quay.io/buildah/stable:latest\n' >>"$TOOL_IMAGES"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "BUILDAH_IMAGE"
  End

  It 'rejects an unresolvable ARG in a Dockerfile FROM line'
    printf 'FROM ${MISSING_ARG} AS build\n' >"$DOCKERFILE"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "unresolvable"
  End

  It 'rejects a missing ALPINE_IMAGE entry'
    write_tool_images_without ALPINE_IMAGE
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "missing pinned image entry: ALPINE_IMAGE"
  End

  It 'rejects a bare-tag ALPINE_IMAGE entry'
    append_tool_image 'ALPINE_IMAGE=alpine:latest'
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "malformed pinned image for ALPINE_IMAGE"
    The stderr should include "alpine:latest"
  End

  It 'rejects a malformed ALPINE_IMAGE digest'
    append_tool_image "ALPINE_IMAGE=alpine:3.24.2@sha256:$(printf 'a%.0s' $(seq 1 63))"
    When run env CI_TOOL_IMAGES_FILE="$TOOL_IMAGES" DOCKERFILE_PATH="$DOCKERFILE" sh "$GUARD"
    The status should be failure
    The stderr should include "malformed pinned image for ALPINE_IMAGE"
  End
End
