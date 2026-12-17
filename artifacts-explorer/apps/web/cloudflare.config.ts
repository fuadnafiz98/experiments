import { bindings, defineConfig } from "cf/config";
import * as entrypoint from "./worker/index.ts" with { type: "cf-worker" };

/*
  The live repository browser at /api/artifacts stays closed until all three
  ACCESS_* settings are filled in. Set them in the shell (or a .env file that
  your shell loads) before `npm run build` or `npm run deploy`; they are
  public values, not secrets. See README.md, "Use a bound repository".
*/
// The config runs in Node; this file is also type-checked with the Worker, which has no Node types.
declare const process: { env: Record<string, string | undefined> };
const env = (name: string) => process.env[name] ?? "";

export default defineConfig({
  worker: {
    name: "artifacts-explorer",
    entrypoint,
    compatibilityDate: "2026-12-17",
    assets: {
      notFoundHandling: "single-page-application",
      runWorkerFirst: ["/api/*"],
    },
    env: {
      // Local development uses the Artifacts simulator, never the deployed service.
      ARTIFACTS: bindings.artifacts({ namespace: "default", dev: { remote: false } }),
      ARTIFACTS_NAMESPACE: bindings.text("default"),
      // Cloudflare Access team domain, such as "acme.cloudflareaccess.com".
      ACCESS_TEAM_DOMAIN: bindings.text(env("ACCESS_TEAM_DOMAIN")),
      // The Access application's audience (AUD) tag.
      ACCESS_AUD: bindings.text(env("ACCESS_AUD")),
      // Comma-separated "email=repo1|repo2" entries, or "email=*" for every repo in the namespace.
      ARTIFACTS_READERS: bindings.text(env("ARTIFACTS_READERS")),
    },
  },
});
