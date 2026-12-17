import { cloudflare } from "@cloudflare/vite-plugin";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";
import { RUNNER_PORT, startRunner } from "./agent-runner/runner.ts";

/**
 * Starts Memory Garden's local agent runner next to the dev and preview
 * servers. The runner runs `git` against the local Artifacts simulator with
 * tokens the Worker mints, because the binding has no file-write method.
 */
function gardenRunner(): Plugin {
  return {
    name: "memory-garden-agent-runner",
    configureServer(server) {
      const stop = startRunner((message) => server.config.logger.info(message));
      server.httpServer?.on("close", stop);
    },
    configurePreviewServer(server) {
      const stop = startRunner((message) => server.config.logger.info(message));
      server.httpServer?.on("close", stop);
    },
  };
}

export default defineConfig(({ command }) => {
  // Only local servers get a runner. `vite build` leaves the URL empty unless
  // GARDEN_RUNNER_URL is set (npm run preview:garden sets it; npm run deploy
  // clears it), so a deployed Worker keeps Memory Garden switched off.
  if (command === "serve") process.env.GARDEN_RUNNER_URL ??= `http://127.0.0.1:${RUNNER_PORT}`;
  return {
    plugins: [react(), tailwindcss(), cloudflare(), ...(command === "serve" ? [gardenRunner()] : [])],
  };
});
