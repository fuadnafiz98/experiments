import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@workspace/ui/components/item";
import { loggingFetch } from "../lib/request-log";
import type { FixtureUser } from "../lib/session";

interface Probe {
  id: string;
  title: string;
  description: string;
  method: "GET" | "POST" | "DELETE";
  url: string;
  body?: unknown;
  /** What the policy should answer for this viewer. */
  expect: (viewer: FixtureUser | null) => number;
}

const FIXTURE = "/api/fixture/artifacts/namespaces/acme-agents";

export const probes: readonly Probe[] = [
  {
    id: "list",
    title: "List repositories",
    description: "Allowed for a signed-in viewer. filterRepos trims the list to the repos they may read.",
    method: "GET",
    url: `${FIXTURE}/repos`,
    expect: (viewer) => (viewer ? 200 : 401),
  },
  {
    id: "hidden-repo",
    title: "Read a repository outside the policy",
    description: "edge-auth-worker exists in the mock, but no fixture user may read it.",
    method: "GET",
    url: `${FIXTURE}/repos/edge-auth-worker/_sdk/refs`,
    expect: (viewer) => (viewer ? 403 : 401),
  },
  {
    id: "agent-run",
    title: "Read agent-run-review",
    description: "Maya may read it. Guest may not.",
    method: "GET",
    url: `${FIXTURE}/repos/agent-run-review/_sdk/refs`,
    expect: (viewer) => (!viewer ? 401 : viewer.repos.includes("agent-run-review") ? 200 : 403),
  },
  {
    id: "other-namespace",
    title: "Read another namespace",
    description: "eu-sandboxes is seeded by the mock but is outside every viewer's namespace.",
    method: "GET",
    url: "/api/fixture/artifacts/namespaces/eu-sandboxes/repos",
    expect: (viewer) => (viewer ? 403 : 401),
  },
  {
    id: "delete",
    title: "Delete a repository",
    description: "repo.DELETE is false in the rule map, whoever asks.",
    method: "DELETE",
    url: `${FIXTURE}/repos/agent-checkout-app`,
    expect: () => 403,
  },
  {
    id: "token",
    title: "Mint a git token",
    description: "Token routes are off, so the browser can never get a clone credential.",
    method: "POST",
    url: `${FIXTURE}/tokens`,
    body: { repo: "agent-checkout-app", scope: "read", ttl: 600 },
    expect: () => 403,
  },
  {
    id: "namespaces",
    title: "List every namespace",
    description: "An account-wide route. Blocked by the handler and by the rule map.",
    method: "GET",
    url: "/api/fixture/artifacts/namespaces",
    expect: () => 403,
  },
  {
    id: "live",
    title: "Read the bound namespace",
    description: "/api/artifacts on the ARTIFACTS binding. Refused until a Cloudflare Access policy is configured.",
    method: "GET",
    url: "/api/artifacts/namespaces/default/repos",
    expect: () => 401,
  },
];

interface ProbeResult {
  status: number;
  message: string;
}

async function runProbe(probe: Probe): Promise<ProbeResult> {
  const response = await loggingFetch(probe.url, {
    method: probe.method,
    headers: probe.body ? { "content-type": "application/json" } : undefined,
    body: probe.body ? JSON.stringify(probe.body) : undefined,
  });
  const body = (await response.json().catch(() => null)) as {
    result?: Array<{ name: string }> | { branches?: unknown[] };
    errors?: Array<{ message?: string }>;
  } | null;
  if (!response.ok) return { status: response.status, message: body?.errors?.[0]?.message ?? response.statusText };
  if (Array.isArray(body?.result)) return { status: response.status, message: `Sees ${body.result.map((repo) => repo.name).join(", ") || "no repos"}` };
  return { status: response.status, message: "Allowed" };
}

/** Sends requests the policy should refuse, and shows what the Worker answered. */
export function AccessChecks({ viewer, liveConfigured }: { viewer: FixtureUser | null; liveConfigured: boolean }) {
  const [results, setResults] = useState<Record<string, ProbeResult | "running">>({});
  const [running, setRunning] = useState(false);

  async function run(selected: readonly Probe[]) {
    setRunning(true);
    for (const probe of selected) {
      setResults((current) => ({ ...current, [probe.id]: "running" }));
      const result = await runProbe(probe).catch((error: unknown) => ({ status: 0, message: String(error) }));
      setResults((current) => ({ ...current, [probe.id]: result }));
    }
    setRunning(false);
  }

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-muted-foreground">
          Requests to the Worker as <strong className="text-foreground">{viewer?.name ?? "nobody (signed out)"}</strong>.
        </p>
        <Button size="sm" variant="secondary" disabled={running} onClick={() => void run(probes)}>
          Run all
        </Button>
      </div>
      <ItemGroup className="gap-2">
        {probes.map((probe) => {
          const result = results[probe.id];
          const expected = probe.id === "live" && liveConfigured ? null : probe.expect(viewer);
          const done = result && result !== "running";
          const matches = done && (expected === null || result.status === expected);
          return (
            <Item key={probe.id} variant="muted" size="sm" className="items-start" data-probe={probe.id}>
              <ItemContent className="min-w-0">
                <ItemTitle>{probe.title}</ItemTitle>
                <ItemDescription>{probe.description}</ItemDescription>
                <code className="text-xs break-all text-muted-foreground">
                  {probe.method} {probe.url}
                </code>
                {done && (
                  <div className="mt-1 flex flex-wrap items-center gap-1.5" data-probe-status={result.status}>
                    <Badge variant={result.status >= 400 || result.status === 0 ? "destructive" : "secondary"}>{result.status || "failed"}</Badge>
                    <span className="text-xs">{result.message}</span>
                    {expected !== null && (
                      <Badge variant={matches ? "outline" : "destructive"}>{matches ? "As expected" : `Expected ${expected}`}</Badge>
                    )}
                  </div>
                )}
              </ItemContent>
              <ItemActions>
                <Button size="xs" variant="ghost" disabled={running} onClick={() => void run([probe])}>
                  {result === "running" ? "Sending" : "Send"}
                </Button>
              </ItemActions>
            </Item>
          );
        })}
      </ItemGroup>
    </div>
  );
}
