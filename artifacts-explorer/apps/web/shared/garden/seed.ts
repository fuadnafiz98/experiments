/**
 * Seed history for the three demo workspaces. Each session becomes one
 * commit with a session log and the memory files the agent wrote. The data
 * contains deliberate problems for the health, dream and retro views:
 * duplicate facts, contradictions, a file rewritten again and again, a
 * reverted lesson, stale items, repeated mistakes and a messy dream branch.
 */
import { formatDoc, relativeLink, type MemoryFiles } from "./memory.ts";
import type { GardenNamespace } from "./users.ts";

export interface SeedCommit {
  message: string;
  date: string;
  author: string;
  writes: Record<string, string | null>;
}

export interface SeedRepo {
  namespace: GardenNamespace;
  repo: string;
  description: string;
  main: SeedCommit[];
  tags: Array<{ name: string; at: number }>;
  branches: Array<{ name: string; from: number; commits: SeedCommit[] }>;
}

type Op =
  | { kind: "fact"; path: string; key: string; value: string; title: string; body: string; ttl?: number; links?: string[] }
  | { kind: "lesson"; path: string; title: string; body: string }
  | { kind: "decision"; path: string; title: string; body: string; links?: string[] }
  | { kind: "remove"; path: string; why: string };

interface SessionSeed {
  prompt: string;
  learned: string;
  mistakes?: string[];
  ops?: Op[];
}

interface WorkspaceSpec {
  namespace: GardenNamespace;
  repo: string;
  title: string;
  description: string;
  owner: string;
  agents: [string, string];
  start: string;
  knownGood: number;
  mistakeText: Record<string, string>;
  initial: Op[];
  sessions: SessionSeed[];
}

/* ------------------------------------------------------------------------ */
/* Helpers                                                                   */
/* ------------------------------------------------------------------------ */

const fact = (path: string, key: string, value: string, title: string, body: string, extra: Partial<Extract<Op, { kind: "fact" }>> = {}): Op => ({
  kind: "fact",
  path,
  key,
  value,
  title,
  body,
  ...extra,
});
const lesson = (path: string, title: string, body: string): Op => ({ kind: "lesson", path, title, body });
const decision = (path: string, title: string, body: string, links?: string[]): Op => ({ kind: "decision", path, title, body, links });
const remove = (path: string, why: string): Op => ({ kind: "remove", path, why });

export function addDays(date: string, days: number): string {
  return new Date(Date.parse(`${date}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
}

function related(path: string, links: string[] | undefined): string {
  if (!links?.length) return "";
  return `\n\nRelated: ${links.map((target) => `[${target.split("/").pop()!.replace(/\.md$/, "")}](${relativeLink(path, target)})`).join(", ")}`;
}

function renderOp(op: Op, date: string, session: number): [string, string | null] {
  switch (op.kind) {
    case "fact":
      return [
        op.path,
        formatDoc(
          { key: op.key, value: op.value, updated: date, session, "ttl-days": op.ttl },
          `# ${op.title}\n\n${op.body}${related(op.path, op.links)}\n`,
        ),
      ];
    case "lesson":
      return [op.path, formatDoc({ kind: "lesson", added: date, session }, `# ${op.title}\n\n${op.body}\n`)];
    case "decision":
      return [op.path, formatDoc({ kind: "decision", decided: date, session }, `# ${op.title}\n\n${op.body}${related(op.path, op.links)}\n`)];
    case "remove":
      return [op.path, null];
  }
}

export function sessionPath(n: number): string {
  return `sessions/s-${String(n).padStart(2, "0")}.md`;
}

export function renderSession(spec: { mistakeText: Record<string, string> }, n: number, date: string, agent: string, seed: SessionSeed): string {
  const path = sessionPath(n);
  const changed = (seed.ops ?? []).map((op) =>
    op.kind === "remove" ? `- Removed \`${op.path}\`: ${op.why}` : `- [${op.path}](${relativeLink(path, op.path)})`,
  );
  const mistakes = (seed.mistakes ?? []).map((tag) => `- \`${tag}\`: ${spec.mistakeText[tag] ?? tag}`);
  return formatDoc(
    { session: n, agent, date, prompt: seed.prompt.replace(/\n/g, " "), mistakes: seed.mistakes?.join(", ") },
    [
      `# Session ${n}: ${seed.prompt}`,
      "",
      "## Prompt",
      "",
      `> ${seed.prompt}`,
      "",
      "## What it learned",
      "",
      seed.learned,
      ...(mistakes.length ? ["", "## Mistakes", "", ...mistakes] : []),
      ...(changed.length ? ["", "## Memory changed", "", ...changed] : []),
      "",
    ].join("\n"),
  );
}

function commitMessage(n: number, agent: string, seed: SessionSeed): string {
  const trailers = [`Session: ${n}`, `Agent: ${agent}`];
  if (seed.mistakes?.length) trailers.push(`Mistakes: ${seed.mistakes.join(", ")}`);
  return `session ${n}: ${seed.prompt}\n\n${seed.learned}\n\n${trailers.join("\n")}`;
}

function buildMain(spec: WorkspaceSpec): SeedCommit[] {
  const commits: SeedCommit[] = [];
  const initialWrites: Record<string, string | null> = Object.fromEntries(spec.initial.map((op) => renderOp(op, spec.start, 0)));
  initialWrites["README.md"] = `# ${spec.title} memory\n\n${spec.description}\n\nOwner: ${spec.owner}. Agents: ${spec.agents.join(", ")}.\n\n- [Facts](facts/) and [preferences](preferences/) record one \`key\` and \`value\` each.\n- [Lessons](lessons/) are rules the agents follow.\n- [Decisions](project/decisions/) explain why the project works the way it does.\n- [Sessions](sessions/) log what each agent session did.\n`;
  initialWrites["memory.json"] = `${JSON.stringify(
    { workspace: spec.repo, title: spec.title, owner: spec.owner, agents: spec.agents, format: 1, folders: ["facts", "preferences", "lessons", "project/decisions", "sessions"] },
    null,
    2,
  )}\n`;
  commits.push({ message: `memory: start ${spec.title} memory`, date: spec.start, author: spec.owner, writes: initialWrites });
  spec.sessions.forEach((seed, index) => {
    const n = index + 1;
    const date = addDays(spec.start, n);
    const agent = spec.agents[index % 3 === 2 ? 1 : 0];
    const writes: Record<string, string | null> = Object.fromEntries((seed.ops ?? []).map((op) => renderOp(op, date, n)));
    writes[sessionPath(n)] = renderSession(spec, n, date, agent, seed);
    commits.push({ message: commitMessage(n, agent, seed), date, author: agent, writes });
  });
  return commits;
}

/** The files at the tip of a list of commits. */
export function filesAfter(commits: SeedCommit[]): MemoryFiles {
  const files: MemoryFiles = {};
  for (const commit of commits) {
    for (const [path, text] of Object.entries(commit.writes)) {
      if (text === null) delete files[path];
      else files[path] = text;
    }
  }
  return files;
}

/* ------------------------------------------------------------------------ */
/* Workspace 1: Maya's checkout app                                          */
/* ------------------------------------------------------------------------ */

const checkout: WorkspaceSpec = {
  namespace: "memory-maya",
  repo: "checkout-app",
  title: "Checkout app",
  description: "Memory for the agents that build Acme's storefront checkout: cart, payments, tax and wallets.",
  owner: "Maya Chen",
  agents: ["builder-agent", "review-agent"],
  start: "2026-10-31",
  knownGood: 20,
  mistakeText: {
    "wrong-package-manager": "ran npm install, which wrote a package-lock.json next to pnpm-lock.yaml",
    "float-currency": "added prices as floating point dollars instead of integer cents",
    "skipped-tests": "reported the task done without running the test suite",
    "stale-api-url": "called the old checkout API host that was retired in October",
    "assumed-stripe": "assumed the payment provider is Stripe and wrote a Stripe client",
  },
  initial: [
    fact("preferences/code-style.md", "code-style", "named exports, no default exports", "Code style", "Use named exports. Keep React components in PascalCase files."),
  ],
  sessions: [
    { prompt: "Set up the monorepo and install dependencies", learned: "The repo is a pnpm workspace with apps/web and packages/ui.", ops: [fact("facts/package-manager.md", "package-manager", "pnpm", "Package manager", "Use pnpm 9. Never run npm install; it writes a second lockfile.")] },
    { prompt: "Make the production build pass", learned: "The build runs from the repo root.", ops: [fact("facts/build-command.md", "build-command", "pnpm build", "Build command", "Run `pnpm build` from the root.", { links: ["facts/package-manager.md"] })] },
    { prompt: "Pick a payment provider for card payments", learned: "Acme already has an Adyen merchant account, so cards go through Adyen.", ops: [fact("facts/payments-provider.md", "payments-provider", "Adyen", "Payment provider", "Card payments use Adyen's Sessions flow.", { links: ["project/decisions/001-adyen.md"] }), decision("project/decisions/001-adyen.md", "Use Adyen for card payments", "Acme has an Adyen account with negotiated rates. Stripe was considered and rejected for fees.", ["facts/payments-provider.md"])] },
    { prompt: "Pin the Node version for CI", learned: "CI and local development use Node 22.", ops: [fact("facts/node-version.md", "node-version", "22", "Node version", "Node 22 LTS everywhere; `.nvmrc` holds the exact version.")] },
    { prompt: "Add tax calculation to the order summary", learned: "Tax comes from the internal tax service; its endpoint is moving soon.", mistakes: ["wrong-package-manager"], ops: [fact("facts/tax-service.md", "tax-service", "tax.internal.acme.dev/v1", "Tax service", "Tax quotes come from the v1 tax service until the migration finishes.", { ttl: 10 })] },
    { prompt: "Speed up the build with caching", learned: "Turbo caches the package builds.", ops: [fact("facts/build-command.md", "build-command", "pnpm turbo build", "Build command", "Run `pnpm turbo build` so packages come from the cache.", { links: ["facts/package-manager.md"] })] },
    { prompt: "Show line item prices in the cart", learned: "Money is stored in integer minor units.", mistakes: ["float-currency"], ops: [lesson("lessons/float-currency.md", "Store money in integer cents", "Never use floating point for prices. Use integer minor units and format at the edge.")] },
    { prompt: "Put gift cards behind a feature flag", learned: "The gift cards flag is on for staff only this week.", ops: [fact("facts/feature-flags.md", "gift-cards-flag", "staff only", "Feature flags", "`gift-cards` is enabled for staff accounts only.", { ttl: 7 })] },
    { prompt: "Document the tooling for new agents", learned: "Repeated the package manager in the tooling notes.", ops: [fact("preferences/tooling.md", "package-manager", "pnpm", "Tooling", "Use pnpm for everything. Use Vitest for tests.")] },
    { prompt: "Fix the flaky build on CI", learned: "Turbo's remote cache was stale on CI; plain build is more reliable.", ops: [fact("facts/build-command.md", "build-command", "pnpm build", "Build command", "Run `pnpm build`; the turbo cache is off on CI.", { links: ["facts/package-manager.md"] })] },
    { prompt: "Add a pre-commit check", learned: "Type errors slipped into two commits.", ops: [lesson("lessons/run-typecheck-before-commit.md", "Run the type check before every commit", "Run `pnpm typecheck` before committing, even for one-line changes.")] },
    { prompt: "Make commits faster for docs-only changes", learned: "The type check rule blocked a docs fix for five minutes; the owner asked to drop it.", mistakes: ["wrong-package-manager"], ops: [remove("lessons/run-typecheck-before-commit.md", "revert: the rule was too strict for docs-only commits")] },
    { prompt: "Move the cart to the server", learned: "Carts live in the server session so totals cannot be tampered with.", ops: [decision("project/decisions/002-server-side-cart.md", "Keep the cart on the server", "Client-side carts let users edit totals. The cart is now a server session keyed by user.", ["facts/payments-provider.md"])] },
    { prompt: "Add a card payment form", learned: "Wrote the form against Stripe Elements before checking the provider.", mistakes: ["assumed-stripe"], ops: [fact("facts/payments.md", "payments-provider", "Stripe", "Payments", "Card payments use Stripe Elements.")] },
    { prompt: "Add discount codes", learned: "Discounts apply before tax.", mistakes: ["skipped-tests"] },
    { prompt: "Build only the web app in CI", learned: "Filtering the build to the web app saves two minutes.", ops: [fact("facts/build-command.md", "build-command", "pnpm build --filter web", "Build command", "CI runs `pnpm build --filter web`.", { links: ["facts/package-manager.md"] })] },
    { prompt: "Fetch shipping rates", learned: "Called the retired API host; the new one is api.acme.dev/checkout.", mistakes: ["stale-api-url"], ops: [fact("facts/checkout-api.md", "checkout-api-url", "https://api.acme.dev/checkout", "Checkout API", "The checkout API lives at api.acme.dev/checkout.")] },
    { prompt: "Add Apple Pay", learned: "Apple Pay goes through Adyen too, using the same merchant account.", ops: [decision("project/decisions/003-apple-pay-via-adyen.md", "Apple Pay through Adyen", "Adyen supports Apple Pay in the same Sessions flow, so no second provider is needed.", ["facts/payments-provider.md", "project/decisions/001-adyen.md"])] },
    { prompt: "Upgrade Node for the new test runner", learned: "Vitest 5 wants Node 24; CI now uses Node 24.", ops: [fact("facts/node-version.md", "node-version", "24", "Node version", "Node 24 everywhere; `.nvmrc` holds the exact version.")] },
    { prompt: "Release candidate checks", learned: "All tests pass; this is the last known good state before the wallet work.", ops: [] },
    { prompt: "Write tests for the payment form", learned: "Testing notes landed in a second preferences file.", ops: [fact("preferences/testing.md", "test-runner", "vitest", "Testing", "Use Vitest with the happy-dom environment."), fact("preferences/tests.md", "test-runner", "vitest", "Tests", "Run `pnpm test`; tests live next to the code.")] },
    { prompt: "Bring back build caching", learned: "Turbo's cache works again after the CI fix.", ops: [fact("facts/build-command.md", "build-command", "pnpm turbo build", "Build command", "Run `pnpm turbo build` again; the cache bug is fixed.", { links: ["facts/package-manager.md"] })] },
    { prompt: "Add Google Pay", learned: "Google Pay uses the Adyen component as well.", mistakes: ["wrong-package-manager"] },
    { prompt: "Handle declined payments", learned: "Show the decline reason and keep the cart.", ops: [] },
    { prompt: "Add order confirmation emails", learned: "Emails are sent after the payment webhook, not on redirect.", mistakes: ["skipped-tests"] },
    { prompt: "Fix the address autocomplete", learned: "Autocomplete also called the retired API host.", mistakes: ["stale-api-url"], ops: [fact("facts/api-base-url.md", "checkout-api-url", "https://api.acme.dev/checkout", "API base URL", "Use api.acme.dev/checkout for every checkout call.")] },
    { prompt: "Simplify the CI build", learned: "Back to the plain build to keep CI simple.", ops: [fact("facts/build-command.md", "build-command", "pnpm build", "Build command", "Run `pnpm build`.", { links: ["facts/package-manager.md"] })] },
    { prompt: "Add saved cards for returning users", learned: "Saved cards use Adyen tokens, never raw card numbers.", ops: [] },
    { prompt: "Audit accessibility of the checkout form", learned: "Every field needs a visible label; errors are announced.", ops: [] },
    { prompt: "Prepare the checkout launch", learned: "Launch checklist written; memory needs a clean-up before launch.", ops: [] },
  ],
};

/* ------------------------------------------------------------------------ */
/* Workspace 2: Sam's docs site                                              */
/* ------------------------------------------------------------------------ */

const docs: WorkspaceSpec = {
  namespace: "memory-sam",
  repo: "docs-site",
  title: "Docs site",
  description: "Memory for the agents that write and check Acme's developer documentation.",
  owner: "Sam Okafor",
  agents: ["docs-agent", "link-checker"],
  start: "2026-10-31",
  knownGood: 15,
  mistakeText: {
    "broken-links": "published pages with links to moved pages",
    "wrong-product-name": "wrote \"Acme Cloud\" instead of the product name \"Acme Platform\"",
    "missing-alt-text": "added screenshots without alt text",
  },
  initial: [fact("preferences/voice.md", "voice", "second person, short sentences", "Voice", "Write to the reader as \"you\". Keep sentences short.")],
  sessions: [
    { prompt: "Scaffold the docs site", learned: "The site uses Astro with the Starlight theme.", ops: [fact("facts/framework.md", "framework", "Astro Starlight", "Framework", "The docs are an Astro Starlight site."), decision("project/decisions/001-astro.md", "Build the docs with Astro", "Astro ships static HTML and Starlight gives search and navigation.", ["facts/framework.md"])] },
    { prompt: "Deploy the preview site", learned: "Previews deploy to Cloudflare Pages.", ops: [fact("facts/deploy.md", "deploy-target", "Cloudflare Pages", "Deploy target", "Every branch deploys a Pages preview.")] },
    { prompt: "Write the getting started guide", learned: "The guide assumes Node 22.", ops: [] },
    { prompt: "Migrate the old API reference", learned: "Moved 40 pages; several old links broke.", mistakes: ["broken-links"] },
    { prompt: "Add site search", learned: "Pagefind indexes the static build.", ops: [fact("facts/search.md", "search-provider", "Pagefind", "Search", "Search uses Pagefind, built at deploy time.")] },
    { prompt: "Write the product overview", learned: "The product is named Acme Platform.", mistakes: ["wrong-product-name"], ops: [fact("facts/product-name.md", "product-name", "Acme Platform", "Product name", "Always write \"Acme Platform\". \"Acme Cloud\" was retired in 2025.")] },
    { prompt: "Announce the docs freeze", learned: "Docs are frozen for the release until the 10th.", ops: [fact("facts/release-freeze.md", "release-freeze", "until 2026-11-10", "Release freeze", "No new pages until the release ships.", { ttl: 5 })] },
    { prompt: "Set up link checking", learned: "Lychee runs on every pull request.", ops: [lesson("lessons/check-links.md", "Run the link checker before publishing", "Run `pnpm check:links`. Fix or redirect every broken link.")] },
    { prompt: "Rename the SDK pages", learned: "Renamed pages need redirects.", mistakes: ["broken-links"] },
    { prompt: "Add the versioned docs switcher", learned: "Each major version keeps its own folder.", ops: [decision("project/decisions/002-versioned-docs.md", "Keep one folder per major version", "Readers on v1 still need their docs. Each version is a folder with its own sidebar.")] },
    { prompt: "Move hosting", learned: "Moved to Workers static assets for redirects.", ops: [fact("facts/deploy.md", "deploy-target", "Workers static assets", "Deploy target", "The site deploys as a Worker with static assets.")] },
    { prompt: "Document the tooling", learned: "Wrote the framework again in the tooling page.", ops: [fact("facts/site-framework.md", "framework", "Astro Starlight", "Site framework", "Astro with Starlight. Content lives in src/content/docs.")] },
    { prompt: "Add screenshots to the quickstart", learned: "Screenshots added at 2x.", mistakes: ["missing-alt-text"] },
    { prompt: "Set a screenshot rule", learned: "Screenshots should be 2x PNGs.", ops: [lesson("lessons/screenshots-at-2x.md", "Take screenshots at 2x", "Capture every screenshot at device scale factor 2.")] },
    { prompt: "Shrink the repo", learned: "2x PNGs doubled the repo size; Sam reverted the rule.", ops: [remove("lessons/screenshots-at-2x.md", "revert: 2x screenshots made the repo too large")] },
    { prompt: "Write the style guide", learned: "The voice rule is repeated in the style guide.", ops: [fact("preferences/style-guide.md", "voice", "second person, short sentences", "Style guide", "Use \"you\", short sentences and plain words.")] },
    { prompt: "Add the changelog page", learned: "The changelog is generated from release notes.", ops: [] },
    { prompt: "Write the billing guide", learned: "Used the old product name again.", mistakes: ["wrong-product-name"] },
    { prompt: "Go back to Pages", learned: "Pages redirects now cover our needs; moved back.", ops: [fact("facts/deploy.md", "deploy-target", "Cloudflare Pages", "Deploy target", "The site deploys to Cloudflare Pages again.")] },
    { prompt: "Evaluate hosted search", learned: "Tried Algolia DocSearch for better ranking.", ops: [fact("facts/search-engine.md", "search-provider", "Algolia DocSearch", "Search engine", "Search uses Algolia DocSearch.")] },
    { prompt: "Restructure the guides", learned: "Moved guides into topic folders; links broke again.", mistakes: ["broken-links"] },
    { prompt: "Show a beta banner", learned: "The beta banner shows on the v2 pages for two weeks.", ops: [fact("facts/beta-banner.md", "beta-banner", "v2 pages", "Beta banner", "Show the beta banner on v2 pages.", { ttl: 14 })] },
    { prompt: "Add code tabs", learned: "Code tabs remember the reader's language.", ops: [] },
    { prompt: "Add diagrams to the architecture page", learned: "Diagrams added without alt text.", mistakes: ["missing-alt-text"] },
    { prompt: "Tune page titles for search", learned: "Titles start with the task, not the product.", ops: [] },
    { prompt: "Write the error reference", learned: "Each error code has its own anchor.", ops: [] },
    { prompt: "Translate the quickstart", learned: "Translations live in locale folders.", ops: [] },
    { prompt: "Add the tutorial video", learned: "The video embed needs a transcript and alt text.", mistakes: ["missing-alt-text"] },
    { prompt: "Review the docs for launch", learned: "Most pages pass review.", ops: [] },
    { prompt: "Plan the next docs sprint", learned: "Memory has duplicates and an unresolved search decision.", ops: [] },
  ],
};

/* ------------------------------------------------------------------------ */
/* Workspace 3: Priya's data pipeline                                        */
/* ------------------------------------------------------------------------ */

const pipeline: WorkspaceSpec = {
  namespace: "memory-priya",
  repo: "data-pipeline",
  title: "Data pipeline",
  description: "Memory for the agents that run Acme's analytics pipeline: CRM and order data into the warehouse.",
  owner: "Priya Raman",
  agents: ["etl-agent", "qa-agent"],
  start: "2026-10-31",
  knownGood: 22,
  mistakeText: {
    "timezone-naive": "compared timestamps without a time zone",
    "full-refresh": "ran a full refresh instead of an incremental load",
    "missing-dedupe": "loaded rows twice because the merge key was missing",
  },
  initial: [fact("preferences/sql-style.md", "sql-style", "lowercase keywords, CTEs over subqueries", "SQL style", "Write lowercase keywords and use CTEs.")],
  sessions: [
    { prompt: "Connect the warehouse", learned: "The warehouse is BigQuery in the analytics project.", ops: [fact("facts/warehouse.md", "warehouse", "BigQuery", "Warehouse", "All models land in BigQuery, dataset `analytics`.")] },
    { prompt: "Load CRM accounts", learned: "Accounts come from Salesforce.", ops: [fact("facts/source-crm.md", "crm-source", "Salesforce", "CRM source", "Accounts and contacts come from Salesforce.")] },
    { prompt: "Schedule the loads", learned: "Loads run hourly.", ops: [fact("facts/schedule.md", "schedule", "hourly", "Schedule", "The pipeline runs every hour on the hour.")] },
    { prompt: "Load orders", learned: "Order timestamps are UTC.", mistakes: ["timezone-naive"] },
    { prompt: "Pick a transformation approach", learned: "Load raw data, then transform in the warehouse.", ops: [decision("project/decisions/001-elt.md", "Load first, transform in the warehouse", "ELT keeps raw data for replays.", ["facts/warehouse.md"])] },
    { prompt: "Backfill last month", learned: "The backfill window is the last 30 days.", ops: [fact("facts/backfill-window.md", "backfill-window", "30 days", "Backfill window", "Backfills cover 30 days until the November backfill is done.", { ttl: 7 })] },
    { prompt: "Fix the slow orders model", learned: "Rebuilt the whole table by accident.", mistakes: ["full-refresh"] },
    { prompt: "Write up the November 4 incident", learned: "Loads paused for an incident; resume after the fix.", ops: [fact("facts/incident-1104.md", "incident-1104", "loads paused", "Incident 1104", "Order loads are paused until the vendor fixes the export.", { ttl: 10 })] },
    { prompt: "Make dashboards fresher", learned: "Loads now run every 15 minutes.", ops: [fact("facts/schedule.md", "schedule", "every 15 minutes", "Schedule", "The pipeline runs every 15 minutes.")] },
    { prompt: "Make loads safe to rerun", learned: "Every load merges on a key.", ops: [lesson("lessons/idempotent-loads.md", "Make every load idempotent", "Merge on a key so a rerun never duplicates rows.")] },
    { prompt: "Add daily revenue", learned: "Revenue days follow the store's time zone.", mistakes: ["timezone-naive"] },
    { prompt: "Load refunds", learned: "Refunds loaded twice without a merge key.", mistakes: ["missing-dedupe"] },
    { prompt: "Adopt dbt", learned: "Models move to dbt.", ops: [decision("project/decisions/002-dbt.md", "Use dbt for models", "dbt gives tests and lineage for every model.", ["project/decisions/001-elt.md"])] },
    { prompt: "Document the sources", learned: "Repeated the CRM source in the sources page.", ops: [fact("facts/crm.md", "crm-source", "Salesforce", "CRM", "Salesforce is the CRM; use the bulk API.")] },
    { prompt: "Speed up the orders load", learned: "Ran a full refresh again.", mistakes: ["full-refresh"] },
    { prompt: "Protect production tables", learned: "Added a rule against dropping tables.", ops: [lesson("lessons/never-drop-tables.md", "Never drop production tables", "Agents must not run DROP TABLE in production.")] },
    { prompt: "Try a new warehouse for the finance team", learned: "Wrote models for Snowflake by mistake; finance uses BigQuery too.", ops: [fact("facts/warehouse-target.md", "warehouse", "Snowflake", "Warehouse target", "Finance models target Snowflake."), remove("lessons/never-drop-tables.md", "revert: the rule blocked dbt's own table swaps")] },
    { prompt: "Add order cohorts", learned: "Cohorts by first order month.", ops: [] },
    { prompt: "Fix the weekly report", learned: "Week boundaries were off by a time zone.", mistakes: ["timezone-naive"] },
    { prompt: "Cut warehouse costs", learned: "Hourly loads are enough; went back to hourly.", ops: [fact("facts/schedule.md", "schedule", "hourly", "Schedule", "The pipeline runs hourly to save cost.")] },
    { prompt: "Add data tests", learned: "Every model has unique and not-null tests.", ops: [] },
    { prompt: "Write the formatting guide", learned: "The SQL style rule is repeated in the formatting guide.", ops: [fact("preferences/formatting.md", "sql-style", "lowercase keywords, CTEs over subqueries", "Formatting", "Lowercase keywords, CTEs, one column per line.")] },
    { prompt: "Load support tickets", learned: "Tickets loaded twice on retry.", mistakes: ["missing-dedupe"] },
    { prompt: "Add a freshness alert", learned: "Alert when a source is two hours late.", ops: [] },
    { prompt: "Document lineage", learned: "dbt docs publish lineage.", ops: [] },
    { prompt: "Fix the hourly snapshot", learned: "Snapshots compared local and UTC times.", mistakes: ["timezone-naive"] },
    { prompt: "Archive old raw tables", learned: "Raw tables older than a year move to cold storage.", ops: [] },
    { prompt: "Add customer lifetime value", learned: "LTV uses net revenue after refunds.", ops: [] },
    { prompt: "Review pipeline costs", learned: "Costs are down 30 percent.", ops: [] },
    { prompt: "Plan the next quarter", learned: "Memory needs consolidation before the finance work.", ops: [] },
  ],
};

export const workspaceSpecs = [checkout, docs, pipeline];

/* ------------------------------------------------------------------------ */
/* Branches: a messy dream left over from an earlier night                   */
/* ------------------------------------------------------------------------ */

function messyDream(spec: WorkspaceSpec, base: SeedCommit[]): SeedRepo["branches"][number] {
  const from = spec.knownGood + 2;
  const files = filesAfter(base.slice(0, from + 1));
  const date = addDays(spec.start, from + 1);
  const keyed = Object.keys(files).filter((path) => path.startsWith("facts/"));
  const victim = keyed.sort()[0]!;
  return {
    name: `dream/${date}`,
    from,
    commits: [
      {
        message: `dream: merge facts (interrupted)\n\nThis run stopped halfway. It deleted ${victim} without merging it anywhere.`,
        date,
        author: "dream-agent",
        writes: { [victim]: null },
      },
      {
        message: "dream: lessons draft\n\nWrote a draft lesson that repeats an existing one.",
        date,
        author: "dream-agent",
        writes: {
          "lessons/draft-be-careful.md": formatDoc({ kind: "lesson", added: date }, "# Be careful\n\nBe careful with everything. Double check things.\n"),
          [`dreams/${date}.md`]: `# Dream ${date}\n\nThis run did not finish. Review before merging.\n`,
        },
      },
    ],
  };
}

export function seedRepos(): SeedRepo[] {
  return workspaceSpecs.map((spec) => {
    const main = buildMain(spec);
    const branches = spec.repo === "docs-site" ? [] : [messyDream(spec, main)];
    return {
      namespace: spec.namespace,
      repo: spec.repo,
      description: spec.description,
      main,
      tags: [{ name: "known-good", at: spec.knownGood }],
      branches,
    };
  });
}

/* ------------------------------------------------------------------------ */
/* Starter template and the "run a session" button                           */
/* ------------------------------------------------------------------------ */

export const STARTER_REPO = "starter-memory";

export function starterFiles(owner: string): Record<string, string> {
  return {
    "README.md": `# Starter memory\n\nA template for new workspace memory. Fork it to start a workspace.\n\nOwner: ${owner}.\n`,
    "memory.json": `${JSON.stringify({ workspace: "starter", format: 1, folders: ["facts", "preferences", "lessons", "project/decisions", "sessions"] }, null, 2)}\n`,
    "facts/README.md": "# Facts\n\nOne file per fact, with `key` and `value` in the front matter.\n",
    "preferences/README.md": "# Preferences\n\nHow the owner likes things done.\n",
    "lessons/README.md": "# Lessons\n\nRules agents learned the hard way. Dreams add to this folder.\n",
    "project/decisions/README.md": "# Decisions\n\nOne file per decision, with the reason.\n",
    "sessions/README.md": "# Sessions\n\nOne log per agent session.\n",
  };
}

const extraSessions: Array<(n: number, mistake: string) => SessionSeed> = [
  (_n, mistake) => ({ prompt: "Fix a typo the user reported", learned: "Small fixes still need the full checks.", mistakes: [mistake] }),
  (n) => ({
    prompt: "Record the on-call contact",
    learned: "Recorded who to page for incidents.",
    ops: [fact(`facts/on-call-${n}.md`, "on-call", "the workspace owner", "On-call", "Page the workspace owner for incidents.")],
  }),
  () => ({ prompt: "Write release notes", learned: "Release notes go in the changelog.", ops: [] }),
];

/** A new scripted session, for the "Run an agent session" button. */
export function nextSession(spec: { mistakeText: Record<string, string> }, files: MemoryFiles, agent: string, date: string): SeedCommit {
  const numbers = Object.keys(files)
    .map((path) => /^sessions\/s-(\d+)\.md$/.exec(path)?.[1])
    .filter(Boolean)
    .map(Number);
  const archived = /\| (\d+) \|/g;
  for (const match of (files["sessions/archive.md"] ?? "").matchAll(archived)) numbers.push(Number(match[1]));
  const n = Math.max(0, ...numbers) + 1;
  const mistake = Object.keys(spec.mistakeText)[0] ?? "skipped-checks";
  const seed = extraSessions[n % extraSessions.length]!(n, mistake);
  const writes: Record<string, string | null> = Object.fromEntries((seed.ops ?? []).map((op) => renderOp(op, date, n)));
  writes[sessionPath(n)] = renderSession(spec, n, date, agent, seed);
  return { message: commitMessage(n, agent, seed), date, author: agent, writes };
}

/** Mistake descriptions for a workspace; forks and new workspaces get generic ones. */
export function mistakeTextFor(repo: string): Record<string, string> {
  const spec = workspaceSpecs.find((item) => repo === item.repo || repo.startsWith(`${item.repo}--`));
  return spec?.mistakeText ?? { "skipped-checks": "finished without running the checks" };
}
