# syntax=docker/dockerfile:1
FROM oven/bun:1.4.5-slim AS bun

FROM node:22-bookworm AS build
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
WORKDIR /app
COPY package.json bun.lock upstream.json ./
COPY scripts/ scripts/
COPY src/files.ts src/
COPY workers/ workers/
RUN --mount=type=secret,id=trust,target=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt bun scripts/build.ts

FROM node:22-bookworm AS dependencies
COPY --from=bun /usr/local/bin/bun /usr/local/bin/bun
WORKDIR /app
COPY package.json bun.lock ./
RUN --mount=type=secret,id=trust,target=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt bun install --frozen-lockfile --production
RUN mkdir -p /out/usr/local/bin /out/data /out/app \
    && cp /usr/local/bin/bun /out/usr/local/bin/bun \
    && rm node_modules/workerd/bin/workerd \
    && strip node_modules/@cloudflare/workerd-linux-*/bin/workerd node_modules/@duckdb/node-bindings-linux-*/libduckdb.so \
    && rm -rf node_modules/workerd/worker.mjs \
        node_modules/sharp node_modules/@img node_modules/miniflare/dist/local-explorer-ui \
    && find node_modules -name '*.map' -delete \
    && cp -r node_modules /out/app/node_modules \
    && chown 10001:10001 /out/data

FROM gcr.io/distroless/cc-debian13
COPY --from=dependencies /out/ /
WORKDIR /app
COPY --from=build /app/dist dist/
COPY package.json ./
COPY src/ src/
ENV DATA_DIR=/data PORT=8080 HOME=/tmp
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=3 \
    CMD ["bun", "-e", "process.exit((await fetch('http://127.0.0.1:' + process.env.PORT + '/healthz')).ok ? 0 : 1)"]
ENTRYPOINT ["bun", "src/main.ts"]
