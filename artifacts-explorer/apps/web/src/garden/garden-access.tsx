import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Item, ItemActions, ItemContent, ItemDescription, ItemGroup, ItemTitle } from "@workspace/ui/components/item";
import { accessTo, homeNamespace, type GardenUserId } from "../../shared/garden/users";
import { loggingFetch } from "../lib/request-log";
import { GARDEN_BASE_URL } from "./garden-data";

/** The seeded workspaces, one per namespace. */
const WORKSPACES = [
  { namespace: "memory-maya", repo: "checkout-app" },
  { namespace: "memory-sam", repo: "docs-site" },
  { namespace: "memory-priya", repo: "data-pipeline" },
] as const;

interface Probe {
  id: string;
  title: string;
  description: string;
  method: "GET" | "POST" | "DELETE";
  url: string;
  body?: unknown;
  signedOut?: boolean;
  /** The status the policy should answer, or "refused" for the git push check. */
  expect: number | "refused";
}

function probesFor(user: GardenUserId): Probe[] {
  const home = WORKSPACES.find((workspace) => workspace.namespace === homeNamespace(user))!;
  const foreign = WORKSPACES.find((workspace) => !accessTo(user, workspace.namespace, workspace.repo))!;
  const readOnly = WORKSPACES.find((workspace) => accessTo(user, workspace.namespace, workspace.repo) === "read") ?? foreign;
  const refs = (workspace: { namespace: string; repo: string }) => `${GARDEN_BASE_URL}/namespaces/${workspace.namespace}/repos/${workspace.repo}/_sdk/refs`;
  return [
    {
      id: "own",
      title: "Read your own memory",
      description: "The control: a read your grants allow.",
      method: "GET",
      url: refs(home),
      expect: 200,
    },
    {
      id: "signed-out",
      title: "Read while signed out",
      description: "The same request without the demo sign-in cookie.",
      method: "GET",
      url: refs(home),
      signedOut: true,
      expect: 401,
    },
    {
      id: "other-user",
      title: "Read another user's memory",
      description: `${foreign.namespace}/${foreign.repo} is not shared with you.`,
      method: "GET",
      url: refs(foreign),
      expect: 403,
    },
    {
      id: "read-only-write",
      title: "Write to a read-only workspace",
      description:
        readOnly === foreign
          ? `You have no read-only grant, so this writes to ${foreign.namespace}/${foreign.repo}, which you cannot see at all.`
          : `You can read ${readOnly.namespace}/${readOnly.repo} but not write to it.`,
      method: "POST",
      url: `/api/garden/repos/${readOnly.namespace}/${readOnly.repo}/session`,
      body: {},
      expect: 403,
    },
    {
      id: "mint",
      title: "Mint a git token from the browser",
      description: "tokens.POST is false in the rule map. Only the Worker mints tokens, for its own agent jobs.",
      method: "POST",
      url: `${GARDEN_BASE_URL}/namespaces/${home.namespace}/tokens`,
      body: { repo: home.repo, scope: "write", ttl: 300 },
      expect: 403,
    },
    {
      id: "delete",
      title: "Delete your own workspace",
      description: "repo.DELETE is false for everyone, owners included.",
      method: "DELETE",
      url: `${GARDEN_BASE_URL}/namespaces/${home.namespace}/repos/${home.repo}`,
      expect: 403,
    },
    {
      id: "namespaces",
      title: "List every namespace",
      description: "An account-wide route, refused by the rule map.",
      method: "GET",
      url: `${GARDEN_BASE_URL}/namespaces`,
      expect: 403,
    },
    {
      id: "wrong-repo-token",
      title: "Push with a token for a different repository",
      description: `The Worker mints a write token for ${home.repo}, and the runner pushes with it to starter-memory. Artifacts must refuse the push.`,
      method: "POST",
      url: "/api/garden/checks/wrong-repo-token",
      expect: "refused",
    },
  ];
}

interface ProbeResult {
  status: number;
  message: string;
  refused?: boolean;
}

async function runProbe(probe: Probe): Promise<ProbeResult> {
  const response = await loggingFetch(probe.url, {
    method: probe.method,
    credentials: probe.signedOut ? "omit" : "same-origin",
    headers: probe.body ? { "content-type": "application/json" } : undefined,
    body: probe.body ? JSON.stringify(probe.body) : undefined,
  });
  const body = (await response.json().catch(() => null)) as {
    error?: string;
    errors?: Array<{ message?: string }>;
    refused?: boolean;
    status?: number;
    message?: string;
  } | null;
  if (probe.expect === "refused" && response.ok && body) {
    return { status: body.status ?? 0, refused: body.refused, message: body.refused ? `Artifacts refused the push: ${body.message}` : "The push was accepted" };
  }
  return { status: response.status, message: body?.error ?? body?.errors?.[0]?.message ?? (response.ok ? "Allowed" : response.statusText) };
}

/** Requests the Memory Garden policy must refuse, sent as the current demo user. */
export function GardenAccess({ user, userName }: { user: GardenUserId; userName: string }) {
  const probes = probesFor(user);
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
          Requests to the Worker as <strong className="text-foreground">{userName}</strong>. Every check in the rule map runs on each request.
        </p>
        <Button size="sm" variant="secondary" disabled={running} onClick={() => void run(probes)}>
          Run all
        </Button>
      </div>
      <ItemGroup className="gap-2">
        {probes.map((probe) => {
          const result = results[probe.id];
          const done = result && result !== "running";
          const matches = done && (probe.expect === "refused" ? result.refused === true : result.status === probe.expect);
          return (
            <Item key={probe.id} variant="muted" size="sm" className="items-start" data-garden-probe={probe.id}>
              <ItemContent className="min-w-0">
                <ItemTitle>{probe.title}</ItemTitle>
                <ItemDescription>{probe.description}</ItemDescription>
                <code className="text-xs break-all text-muted-foreground">
                  {probe.method} {probe.url}
                  {probe.signedOut ? " (no cookie)" : ""}
                </code>
                {done && (
                  <div className="mt-1 flex flex-wrap items-center gap-1.5" data-probe-status={result.status} data-probe-match={matches ? "yes" : "no"}>
                    <Badge variant={result.status >= 400 || result.status === 0 ? "destructive" : "secondary"}>{result.status || "failed"}</Badge>
                    <span className="text-xs">{result.message}</span>
                    <Badge variant={matches ? "outline" : "destructive"}>{matches ? "As expected" : `Expected ${probe.expect}`}</Badge>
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
      <p className="text-xs text-muted-foreground">
        The local simulator answers a push with another repository's token with 401. The Artifacts docs say production answers 403; either way the push is refused.
      </p>
    </div>
  );
}
