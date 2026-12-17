import type { MockRepoFixture } from "@cloudflare/artifacts/mock";

/** The namespace the SDK mock seeds, and the repo its docs open by default. */
export const FIXTURE_NAMESPACE = "acme-agents";
export const DEFAULT_FIXTURE_REPO = "agent-checkout-app";

/**
 * One coding-agent session stored as a git repository, the way Cloudflare
 * describes Artifacts: a prompt log, the files the agent wrote, and two
 * competing attempts on their own branches.
 */
export const AGENT_RUN_REPO = "agent-run-review";

const HOUR = 3600;
const now = Math.floor(Date.now() / 1000);

const lead = { name: "Maya Chen", email: "maya@example.com" };
const agentA = { name: "checkout-agent[bot]", email: "checkout-agent@example.com" };
const agentB = { name: "retry-agent[bot]", email: "retry-agent@example.com" };

const readme = `# Agent run review

This repository holds one coding-agent session. Each prompt, tool call and
file change is a commit, so you can read the session like a pull request.

| Path | What it holds |
| --- | --- |
| \`session/prompt-log.md\` | The task and every follow-up prompt |
| \`src/retry.ts\` | The helper the agent was asked to fix |
| \`test/retry.test.ts\` | The flaky test from the bug report |
| \`evals/results.csv\` | Test runs for each attempt |

## Branches

- \`main\` has the reviewed baseline.
- \`agent/backoff\` and \`agent/idempotency-key\` are two attempts started from the same commit.
  Open **Compare** to diff each one against \`main\`.
`;

const promptLog = (entries: string[]) =>
  `# Prompt log\n\n${entries.map((entry, index) => `## ${index + 1}. ${entry}`).join("\n\n")}\n`;

const retryV1 = `export async function withRetry<T>(run: () => Promise<T>, attempts = 3): Promise<T> {
  let lastError: unknown;
  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      return await run();
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError;
}
`;

const retryBackoff = `export interface RetryOptions {
  attempts?: number;
  baseDelayMs?: number;
  sleep?: (ms: number) => Promise<void>;
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export async function withRetry<T>(run: () => Promise<T>, options: RetryOptions = {}): Promise<T> {
  const { attempts = 3, baseDelayMs = 50, sleep = defaultSleep } = options;
  let lastError: unknown;
  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      return await run();
    } catch (error) {
      lastError = error;
      if (attempt < attempts - 1) await sleep(baseDelayMs * 2 ** attempt);
    }
  }
  throw lastError;
}
`;

const retryIdempotent = `export async function withRetry<T>(
  run: (idempotencyKey: string) => Promise<T>,
  attempts = 3,
): Promise<T> {
  // One key for every attempt, so the payment API charges the card once.
  const idempotencyKey = crypto.randomUUID();
  let lastError: unknown;
  for (let attempt = 0; attempt < attempts; attempt++) {
    try {
      return await run(idempotencyKey);
    } catch (error) {
      lastError = error;
    }
  }
  throw lastError;
}
`;

const testV1 = `import { expect, test } from "vitest";
import { withRetry } from "../src/retry";

test("retries a failing charge", async () => {
  let calls = 0;
  const result = await withRetry(async () => {
    calls++;
    if (calls < 3) throw new Error("gateway timeout");
    return "charged";
  });
  expect(result).toBe("charged");
});
`;

const testBackoff = `import { expect, test } from "vitest";
import { withRetry } from "../src/retry";

test("waits longer after each failure", async () => {
  const waits: number[] = [];
  let calls = 0;
  const result = await withRetry(
    async () => {
      calls++;
      if (calls < 3) throw new Error("gateway timeout");
      return "charged";
    },
    { sleep: async (ms) => void waits.push(ms) },
  );
  expect(result).toBe("charged");
  expect(waits).toEqual([50, 100]);
});
`;

const testIdempotent = `import { expect, test } from "vitest";
import { withRetry } from "../src/retry";

test("sends the same idempotency key on every attempt", async () => {
  const keys = new Set<string>();
  let calls = 0;
  await withRetry(async (key) => {
    keys.add(key);
    calls++;
    if (calls < 3) throw new Error("gateway timeout");
    return "charged";
  });
  expect(keys.size).toBe(1);
});
`;

const evals = (rows: string[]) => `attempt,branch,runs,passed,p95_ms\n${rows.join("\n")}\n`;

const chart = (passed: number) => `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="120" viewBox="0 0 320 120">
  <rect width="320" height="120" rx="16" fill="#f4f4f4"/>
  <text x="20" y="34" font-family="sans-serif" font-size="14" fill="#1a1a1a">Passing runs out of 50</text>
  <rect x="20" y="56" width="280" height="20" rx="10" fill="#e4e4e4"/>
  <rect x="20" y="56" width="${Math.round((passed / 50) * 280)}" height="20" rx="10" fill="#1a1a1a"/>
  <text x="20" y="100" font-family="sans-serif" font-size="12" fill="#5a5a5a">${passed} of 50 passed</text>
</svg>
`;

const baseFiles = {
  "README.md": readme,
  "package.json": `${JSON.stringify({ name: "agent-run-review", private: true, type: "module", scripts: { test: "vitest run" } }, null, 2)}\n`,
  "src/retry.ts": retryV1,
  "test/retry.test.ts": testV1,
};

const baselineFiles = {
  ...baseFiles,
  "session/prompt-log.md": promptLog([
    "Task\n\nThe checkout test `retries a failing charge` fails about one run in five. Find out why and fix it without changing the public API.",
  ]),
  "evals/results.csv": evals(["baseline,main,50,39,812"]),
  "evals/pass-rate.svg": chart(39),
};

export const fixtureRepos: Record<string, Record<string, MockRepoFixture>> = {
  [FIXTURE_NAMESPACE]: {
    [AGENT_RUN_REPO]: {
      description: "One coding-agent session, with two competing fixes on branches",
      commits: [
        { message: "Import checkout retry helper and its flaky test", author: lead, authoredAt: now - 30 * HOUR, files: baseFiles },
        {
          message: "Record the task and a baseline of 50 test runs\n\nThe baseline passes 39 of 50 runs.",
          author: lead,
          authoredAt: now - 28 * HOUR,
          files: baselineFiles,
        },
        {
          message: "Merge the backoff fix after review",
          author: lead,
          authoredAt: now - 2 * HOUR,
          files: {
            ...baselineFiles,
            "src/retry.ts": retryBackoff,
            "test/retry.test.ts": testBackoff,
            "session/prompt-log.md": promptLog([
              "Task\n\nThe checkout test `retries a failing charge` fails about one run in five. Find out why and fix it without changing the public API.",
              "Review\n\nMerged `agent/backoff`. Keep the idempotency idea for the payments team.",
            ]),
            "evals/results.csv": evals(["baseline,main,50,39,812", "merged,main,50,50,236"]),
            "evals/pass-rate.svg": chart(50),
          },
        },
      ],
      branches: {
        "agent/backoff": {
          from: 1,
          commits: [
            {
              message: "Add exponential backoff between attempts\n\nThe gateway rate-limits immediate retries, which explains the failures.",
              author: agentA,
              authoredAt: now - 20 * HOUR,
              files: {
                ...baselineFiles,
                "src/retry.ts": retryBackoff,
                "session/prompt-log.md": promptLog([
                  "Task\n\nThe checkout test fails about one run in five. Find out why and fix it without changing the public API.",
                  "Agent\n\nThe gateway answers 429 to retries sent within 20 ms. Adding exponential backoff with an injectable sleep.",
                ]),
              },
            },
            {
              message: "Make the backoff test deterministic",
              author: agentA,
              authoredAt: now - 19 * HOUR,
              files: {
                ...baselineFiles,
                "src/retry.ts": retryBackoff,
                "test/retry.test.ts": testBackoff,
                "session/prompt-log.md": promptLog([
                  "Task\n\nThe checkout test fails about one run in five. Find out why and fix it without changing the public API.",
                  "Agent\n\nThe gateway answers 429 to retries sent within 20 ms. Adding exponential backoff with an injectable sleep.",
                  "Agent\n\nThe test now records waits instead of sleeping. 50 of 50 runs pass.",
                ]),
                "evals/results.csv": evals(["baseline,main,50,39,812", "backoff,agent/backoff,50,50,236"]),
                "evals/pass-rate.svg": chart(50),
              },
            },
          ],
        },
        "agent/idempotency-key": {
          from: 1,
          commits: [
            {
              message: "Send one idempotency key across retries\n\nChanges the callback signature, which the task asked to avoid.",
              author: agentB,
              authoredAt: now - 18 * HOUR,
              files: {
                ...baselineFiles,
                "src/retry.ts": retryIdempotent,
                "test/retry.test.ts": testIdempotent,
                "session/prompt-log.md": promptLog([
                  "Task\n\nThe checkout test fails about one run in five. Find out why and fix it without changing the public API.",
                  "Agent\n\nDuplicate charges are the bigger risk. Passing an idempotency key to every attempt.",
                ]),
                "evals/results.csv": evals(["baseline,main,50,39,812", "idempotency-key,agent/idempotency-key,50,41,790"]),
                "evals/pass-rate.svg": chart(41),
                "session/api-change.patch": `--- a/src/retry.ts\n+++ b/src/retry.ts\n@@ -1 +1,4 @@\n-export async function withRetry<T>(run: () => Promise<T>, attempts = 3): Promise<T> {\n+export async function withRetry<T>(\n+  run: (idempotencyKey: string) => Promise<T>,\n+  attempts = 3,\n+): Promise<T> {\n`,
              },
            },
          ],
        },
      },
      tags: { "baseline-39-of-50": 1, "reviewed": 2 },
    },
  },
};

/** Who can sign in to the Worker fixture, and what each person may read. */
export const fixtureUsers = {
  maya: {
    id: "maya",
    name: "Maya Chen",
    role: "Reviewer",
    repos: [DEFAULT_FIXTURE_REPO, AGENT_RUN_REPO],
  },
  guest: {
    id: "guest",
    name: "Guest",
    role: "Viewer",
    repos: [DEFAULT_FIXTURE_REPO],
  },
} as const satisfies Record<string, { id: string; name: string; role: string; repos: readonly string[] }>;

export type FixtureUserId = keyof typeof fixtureUsers;

export const isFixtureUserId = (value: unknown): value is FixtureUserId =>
  typeof value === "string" && Object.hasOwn(fixtureUsers, value);
