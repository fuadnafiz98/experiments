import { defineConfig } from "vitest/config";

// Plain Node tests: policy, Access verification and the loader adapter. No Cloudflare plugin needed.
export default defineConfig({
  test: { include: ["test/**/*.test.ts"], environment: "node" },
});
