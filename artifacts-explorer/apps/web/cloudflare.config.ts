import { bindings, defineConfig, exports } from "cf/config";
import * as entrypoint from "./worker/index.ts" with { type: "cf-worker" };

// The config runs in Node; this file is also type-checked with the Worker, which has no Node types.
declare const process: { env: Record<string, string | undefined> };
const env = (name: string) => process.env[name] ?? "";

// Memory Garden runs only against the local simulator: `dev.remote: false` on every namespace.
const local = { dev: { remote: false } } as const;

export default defineConfig({
  worker: {
    name: "artifacts-explorer",
    entrypoint,
    compatibilityDate: "2026-12-17",
    assets: { notFoundHandling: "single-page-application", runWorkerFirst: ["/api/*"] },
    exports: {
      // Memory Garden's activity log: token mints, agent jobs and push events.
      GardenActivity: exports.durableObject({ storage: "sqlite" }),
      // Started by Artifacts push events in the three memory namespaces.
      PushListener: exports.workflow({
        name: "memory-garden-push-listener",
        events: [
          { type: "cf.artifacts.repo.pushed", filter: { namespace: "memory-maya" } },
          { type: "cf.artifacts.repo.pushed", filter: { namespace: "memory-sam" } },
          { type: "cf.artifacts.repo.pushed", filter: { namespace: "memory-priya" } },
        ],
      }),
    },
    env: {
      ARTIFACTS: bindings.artifacts({ namespace: "default", ...local }),
      ARTIFACTS_NAMESPACE: bindings.text("default"),
      ACCESS_TEAM_DOMAIN: bindings.text(env("ACCESS_TEAM_DOMAIN")),
      ACCESS_AUD: bindings.text(env("ACCESS_AUD")),
      ARTIFACTS_READERS: bindings.text(env("ARTIFACTS_READERS")),
      // Memory Garden: one namespace per demo user.
      MEMORY_MAYA: bindings.artifacts({ namespace: "memory-maya", ...local }),
      MEMORY_SAM: bindings.artifacts({ namespace: "memory-sam", ...local }),
      MEMORY_PRIYA: bindings.artifacts({ namespace: "memory-priya", ...local }),
      // Set by vite.config.ts for `vite dev` and `vite preview` only. Empty means Memory Garden is off.
      GARDEN_RUNNER_URL: bindings.text(env("GARDEN_RUNNER_URL")),
      // Optional. With a key in .dev.vars, dreams ask Claude to word new lessons; without one they are fully scripted.
      ANTHROPIC_API_KEY: bindings.secret(),
    },
  },
});
