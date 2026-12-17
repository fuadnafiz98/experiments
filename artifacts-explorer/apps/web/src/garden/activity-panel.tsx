import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@workspace/ui/components/collapsible";
import { ChevronDownIcon, CircleCheckIcon, TriangleAlertIcon } from "@workspace/ui/components/icons";
import { RequestLogPanel } from "../components/request-log-panel";
import { useLive, type ActivityEntry } from "./garden-data";
import { Section } from "./memory-views";

const KIND_LABEL: Record<ActivityEntry["kind"], string> = {
  "token.minted": "Token minted",
  "token.revoked": "Token revoked",
  job: "Agent job",
  push: "Push event",
  denied: "Denied",
  fork: "Fork",
  experiment: "Experiment",
  seed: "Seed",
};

function kindVariant(kind: ActivityEntry["kind"]) {
  if (kind === "denied") return "destructive" as const;
  if (kind === "token.minted" || kind === "push") return "default" as const;
  return "secondary" as const;
}

/**
 * What agents did: every token the Worker minted (scope, lifetime, repo),
 * every git job the runner ran with it, every push event the PushListener
 * Workflow received, and every request this page made.
 */
export function ActivityPanel() {
  const { entries, pushEvents, lastPush, pushEventsMissing } = useLive();
  const newest = [...entries].reverse().slice(0, 120);
  return (
    <div className="grid gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="flex flex-col gap-4">
        {pushEventsMissing ? (
          <Alert variant="destructive" data-push-status="missing">
            <TriangleAlertIcon />
            <AlertTitle>No push event arrived</AlertTitle>
            <AlertDescription>A write finished more than ten seconds ago without a push event. The page refreshed itself after the write anyway.</AlertDescription>
          </Alert>
        ) : (
          <Alert data-push-status={pushEvents ? "received" : "waiting"}>
            <CircleCheckIcon />
            <AlertTitle>{pushEvents ? `Push events work locally: ${pushEvents} received` : "Waiting for a push event"}</AlertTitle>
            <AlertDescription>
              Artifacts sends cf.artifacts.repo.pushed to the PushListener Workflow, which records it here. Each event invalidates artifactsTags.repo for that repository,
              so every view re-reads.
              {lastPush ? ` Latest: ${lastPush.namespace}/${lastPush.repo}, ${lastPush.summary}.` : ""}
            </AlertDescription>
          </Alert>
        )}
        <Section title="Agent activity" description="Written by the Worker and the push Workflow to a Durable Object. You see entries for repositories you can read.">
          <ol className="flex max-h-[75dvh] flex-col divide-y divide-border overflow-y-auto rounded-lg bg-background" aria-label="Agent activity">
            {newest.length === 0 && <li className="px-3 py-2 text-xs text-muted-foreground">Nothing yet.</li>}
            {newest.map((entry) => (
              <ActivityRow key={entry.seq} entry={entry} />
            ))}
          </ol>
        </Section>
      </div>
      <Section title="Requests from this page" description="SDK calls through the garden proxy and calls to Memory Garden endpoints.">
        <div className="max-h-[75dvh] overflow-y-auto">
          <RequestLogPanel />
        </div>
      </Section>
    </div>
  );
}

function ActivityRow({ entry }: { entry: ActivityEntry }) {
  const detail = entry.detail as Record<string, unknown>;
  const commands = Array.isArray(detail.commands) ? (detail.commands as string[]) : null;
  return (
    <li className="flex flex-col gap-1 px-3 py-2 text-xs" data-activity={entry.kind}>
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant={kindVariant(entry.kind)}>{KIND_LABEL[entry.kind]}</Badge>
        <span className="font-mono text-muted-foreground">
          {entry.namespace}/{entry.repo}
        </span>
        {entry.user && <span className="text-muted-foreground">by {entry.user}</span>}
        <span className="ml-auto text-faint tabular-nums">{entry.at.slice(11, 19)}</span>
      </div>
      <p>{entry.summary}</p>
      {entry.kind === "token.minted" && (
        <p className="font-mono text-muted-foreground" data-token>
          id {String(detail.tokenId)} · scope {String(detail.scope)} · ttl {String(detail.ttlSeconds)} s · expires {String(detail.expiresAt)} · for {String(detail.purpose)}
        </p>
      )}
      {commands && commands.length > 0 && (
        <Collapsible>
          <CollapsibleTrigger className="flex cursor-pointer items-center gap-1 text-muted-foreground hover:text-foreground">
            <ChevronDownIcon className="size-3.5" />
            {commands.length} git commands
          </CollapsibleTrigger>
          <CollapsibleContent>
            <pre className="mt-1 overflow-x-auto rounded-md bg-muted px-2 py-1.5 font-mono leading-5 whitespace-pre">{commands.join("\n")}</pre>
          </CollapsibleContent>
        </Collapsible>
      )}
    </li>
  );
}
