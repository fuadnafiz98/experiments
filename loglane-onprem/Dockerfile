# syntax=docker/dockerfile:1
FROM oven/bun:1.4.5-slim AS bun

FROM node:22-bookworm AS build
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
WORKDIR /app
COPY package.json bun.lock upstream.json ./
COPY scripts/ scripts/
COPY workers/ workers/
RUN --mount=type=secret,id=trust,target=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt bun scripts/build.ts

FROM oven/bun:1.4.5-slim AS dependencies
WORKDIR /app
COPY package.json bun.lock ./
RUN --mount=type=secret,id=trust,target=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt bun install --frozen-lockfile --production

FROM oven/bun:1.4.5-slim
RUN mkdir /data && chown 10001:10001 /data
WORKDIR /app
COPY --from=dependencies /app/node_modules node_modules/
COPY --from=build /app/dist dist/
COPY package.json ./
COPY src/ src/
ENV DATA_DIR=/data PORT=8080 HOME=/tmp
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD bun -e "process.exit((await fetch('http://127.0.0.1:' + process.env.PORT + '/healthz')).ok ? 0 : 1)"
ENTRYPOINT ["bun", "src/main.ts"]
