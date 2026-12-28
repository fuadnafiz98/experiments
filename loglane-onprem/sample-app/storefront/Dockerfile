FROM node:22-bookworm-slim
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=secret,id=trust NODE_EXTRA_CA_CERTS=/run/secrets/trust npm ci --omit=dev --no-fund --no-audit
COPY app.js ./
USER node
CMD ["node", "--require", "@opentelemetry/auto-instrumentations-node/register", "app.js"]
