// The benchmark agent for eve. The model is a local, deterministic script
// (see lib/directive-model.ts); it never calls a provider.
import { defineAgent } from "eve";
import { directiveModel } from "./lib/directive-model.ts";

// The run script builds once per world: EVE_BENCH_WORLD=postgres selects the
// Postgres world, anything else the default local (SQLite) world.
const postgres = process.env.EVE_BENCH_WORLD === "postgres";

export default defineAgent({
  model: directiveModel(),
  // A local model is not in the AI Gateway catalog; give its window here so
  // eve does not look it up.
  modelContextWindowTokens: 200_000,
  ...(postgres && { experimental: { workflow: { world: "@workflow/world-postgres" } } }),
});
