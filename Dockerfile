# Multi-stage production image (design D6): dependencies are installed and the
# artifact compiled in a pinned Node build stage; the runtime is a pinned
# distroless Node 26 image — no shell, no package manager, non-root.
#
# The two ARG pins below are the only image digests outside ci/common/tools/tool-images.env.
# They are operator-supplied and validated by the check-digests gate
# (gates.check_digests). Refresh procedure: README, "Refreshing a pinned
# image digest".

ARG NODE_BUILD_IMAGE=node:26.13.1-bookworm-slim@sha256:0042e17d232a87a2cd485be1da7900fca4d10a4ad11b29e9285da1d2e54798c9
ARG NODE_RUNTIME_IMAGE=gcr.io/distroless/nodejs26-debian13:nonroot@sha256:1999add58ac3e8267655ac284abb7a518edd4bc39c2d41fa77beb50844421661

FROM ${NODE_BUILD_IMAGE} AS build
WORKDIR /app

# Node 26 ships without Corepack: pnpm is installed at its exact pinned
# version (packageManager in package.json). Not a project dependency install:
# there is no application lockfile to freeze here (nosemgrep: use-frozen-lockfile-npm).
RUN npm install --global pnpm@12.21.0 # nosemgrep: use-frozen-lockfile-npm

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY tsconfig.json tsconfig.build.json ./
RUN pnpm ci

COPY src ./src
RUN pnpm build

# Keep production dependencies only for the runtime image.
RUN pnpm prune --prod

FROM ${NODE_RUNTIME_IMAGE}
WORKDIR /app
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
COPY --from=build /app/package.json ./package.json
COPY migrations ./migrations

# Non-root runtime (uid 1000); the process binds 3000 by default and never
# needs to write inside the image.
USER 1000:1000
EXPOSE 3000

# The base image's entrypoint is the Node binary; CMD is the script path.
CMD ["dist/server.js"]
HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=3 \
  CMD ["/nodejs/bin/node", "dist/healthcheck.js"]
