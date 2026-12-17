import { useCallback, useEffect, useState } from "react";
import { ArtifactsProvider } from "@cloudflare/artifacts/react";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Button, buttonVariants } from "@workspace/ui/components/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { ArrowLeftIcon, BotIcon, TriangleAlertIcon } from "@workspace/ui/components/icons";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Spinner } from "@workspace/ui/components/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { toast } from "@workspace/ui/components/toast";
import { accessTo, homeNamespace, isGardenUserId, type GardenUserId } from "../../shared/garden/users";
import { formatLocation, parseLocation, type ArtifactsLocation } from "../components/kumo/artifacts/artifacts";
import { RepositoryBrowser } from "../components/repository-browser";
import { loggingFetch } from "../lib/request-log";
import { ActivityPanel } from "./activity-panel";
import { ConnectionsPanel } from "./connections-panel";
import { DreamPanel } from "./dream-panel";
import { ForksPanel } from "./forks-panel";
import { GardenAccess } from "./garden-access";
import { GARDEN_BASE_URL, LiveUpdates, postAction, useGardenSession, useLive, type GardenSession, type Workspace } from "./garden-data";
import { HealthPanel } from "./health-panel";
import { RetroPanel } from "./retro-panel";
import { TimelinePanel } from "./timeline-panel";
import { WorkspaceGallery } from "./workspace-gallery";

const TABS = [
  { id: "timeline", label: "Timeline" },
  { id: "dream", label: "Dream" },
  { id: "forks", label: "Forks" },
  { id: "retro", label: "Retro" },
  { id: "health", label: "Health" },
  { id: "connections", label: "Connections" },
  { id: "browse", label: "Browse" },
  { id: "activity", label: "Activity" },
  { id: "access", label: "Access" },
] as const;
type TabId = (typeof TABS)[number]["id"];

const HOME_REPO: Record<GardenUserId, string> = { maya: "checkout-app", sam: "docs-site", priya: "data-pipeline" };

function isTabId(value: unknown): value is TabId {
  return TABS.some((tab) => tab.id === value);
}

interface Place {
  workspace: Workspace | null;
  tab: TabId;
  /** Where the Kumo block opens on the Browse tab. */
  location: ArtifactsLocation | null;
  /** Bumped to remount the block at `location`. */
  jump: number;
}

function readPlace(): Place {
  const params = new URLSearchParams(window.location.search);
  const [namespace, repo] = (params.get("ws") ?? "").split("/");
  const tab = params.get("tab");
  return {
    workspace: namespace && repo ? { namespace, repo } : null,
    tab: isTabId(tab) ? tab : "timeline",
    location: parseLocation(window.location.hash),
    jump: 0,
  };
}

function writeUrl(place: Place) {
  const params = new URLSearchParams();
  if (place.workspace) params.set("ws", `${place.workspace.namespace}/${place.workspace.repo}`);
  if (place.tab !== "timeline") params.set("tab", place.tab);
  const hash = place.tab === "browse" && place.location ? `#${formatLocation(place.location)}` : "";
  window.history.replaceState(null, "", `/garden?${params.toString()}${hash}`);
}

/**
 * Memory Garden: agent memory as git repositories in Artifacts. Each workspace
 * has a memory repo; agents write to it through git with short-lived tokens
 * the Worker mints, and people review, consolidate, fork and repair it here.
 */
export function GardenApp() {
  const { session, error, signIn } = useGardenSession();
  const [place, setPlace] = useState<Place>(readPlace);
  const userId = session?.user?.id;

  useEffect(() => writeUrl(place), [place]);

  // Keep the selected workspace one the current user can read.
  useEffect(() => {
    if (!isGardenUserId(userId)) return;
    setPlace((current) => {
      if (current.workspace && accessTo(userId, current.workspace.namespace, current.workspace.repo)) return current;
      return { ...current, workspace: { namespace: homeNamespace(userId), repo: HOME_REPO[userId] }, location: null, jump: current.jump + 1 };
    });
  }, [userId]);

  const open = useCallback((location: ArtifactsLocation) => {
    setPlace((current) => ({ ...current, tab: "browse", location, jump: current.jump + 1 }));
  }, []);

  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground">
      <header className="flex flex-col gap-3 border-b border-border px-4 py-3 lg:flex-row lg:items-center lg:gap-6">
        <div className="min-w-0">
          <h1 className="text-lg font-semibold text-title">Memory Garden</h1>
          <p className="text-xs text-muted-foreground">Agent memory that is versioned, reviewable and repairable, kept as git repositories in Cloudflare Artifacts.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 lg:ml-auto">
          {session?.enabled && <Badge variant="outline">Local simulator</Badge>}
          {session && (
            <NativeSelect size="sm" aria-label="Demo user" value={session.user?.id ?? ""} onChange={(event) => void signIn(event.target.value || null)} disabled={!session.enabled}>
              <NativeSelectOption value="">Signed out</NativeSelectOption>
              {session.users.map((user) => (
                <NativeSelectOption key={user.id} value={user.id}>
                  {user.name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
          <a href="/" className={buttonVariants({ variant: "ghost", size: "sm" })}>
            <ArrowLeftIcon />
            Artifacts Explorer
          </a>
        </div>
      </header>

      {error && (
        <div className="p-4">
          <Alert variant="destructive">
            <TriangleAlertIcon />
            <AlertTitle>The Worker did not answer</AlertTitle>
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        </div>
      )}
      {!session && !error && (
        <div className="p-6">
          <Spinner />
        </div>
      )}
      {session && !session.enabled && <Disabled />}
      {session?.enabled && !session.user && <SignedOut session={session} />}
      {session?.enabled && session.user && place.workspace && (
        // Keyed to the user so a sign-in never shows another user's cache.
        <ArtifactsProvider config={{ baseUrl: GARDEN_BASE_URL, fetch: loggingFetch }} namespace={place.workspace.namespace} sessionKey={session.user.id}>
          <LiveUpdates signedIn>
            <Garden session={session} place={place} setPlace={setPlace} open={open} />
          </LiveUpdates>
        </ArtifactsProvider>
      )}
    </div>
  );
}

function Disabled() {
  return (
    <div className="p-6">
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Memory Garden runs only against the local simulator</EmptyTitle>
          <EmptyDescription>
            Start it with npm run dev or npm run preview:garden in apps/web. The agent runner that pushes with git starts with the local server, and the memory bindings
            never reach a real Cloudflare account. A deployed Worker keeps Memory Garden switched off.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  );
}

function SignedOut({ session }: { session: GardenSession }) {
  return (
    <div className="p-6">
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Choose a demo user</EmptyTitle>
          <EmptyDescription>Every memory request answers 401 until you sign in. Each user has different access:</EmptyDescription>
        </EmptyHeader>
        <ul className="flex flex-col gap-1 text-left text-xs">
          {session.users.map((user) => (
            <li key={user.id}>
              <strong className="text-title">{user.name}</strong>: {user.summary}
            </li>
          ))}
        </ul>
      </Empty>
    </div>
  );
}

function Garden({
  session,
  place,
  setPlace,
  open,
}: {
  session: GardenSession;
  place: Place;
  setPlace: React.Dispatch<React.SetStateAction<Place>>;
  open: (location: ArtifactsLocation) => void;
}) {
  const user = session.user!;
  const workspace = place.workspace!;
  const canWrite = isGardenUserId(user.id) && accessTo(user.id, workspace.namespace, workspace.repo) === "write";
  const { afterWrite } = useLive();
  const [running, setRunning] = useState(false);

  async function runSession() {
    setRunning(true);
    try {
      const result = await postAction<{ message: string }>(workspace, "session");
      afterWrite(workspace);
      toast.add({ title: "Agent session committed", description: result.message });
    } catch (error) {
      toast.add({ title: "Agent session failed", description: (error as Error).message });
    } finally {
      setRunning(false);
    }
  }

  const openFile = (path: string) => open({ repo: workspace.repo, file: path, path: path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "" });
  const browseRepo = place.location?.repo ?? workspace.repo;

  return (
    <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-[18rem_minmax(0,1fr)]">
      <aside className="flex min-h-0 flex-col gap-3 rounded-xl bg-panel p-3">
        <WorkspaceGallery
          session={session}
          selected={workspace}
          onSelect={(next) => setPlace((current) => ({ ...current, workspace: next, location: null, jump: current.jump + 1 }))}
        />
      </aside>

      <section className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-mono text-sm text-title" data-workspace={`${workspace.namespace}/${workspace.repo}`}>
            {workspace.namespace}/{workspace.repo}
          </h2>
          <Badge variant={canWrite ? "secondary" : "outline"}>{canWrite ? "You can write" : "Read only"}</Badge>
          <Button size="sm" className="ml-auto" onClick={runSession} disabled={!canWrite || running}>
            {running ? <Spinner /> : <BotIcon />}
            Run an agent session
          </Button>
        </div>

        <Tabs value={place.tab} onValueChange={(value) => isTabId(value) && setPlace((current) => ({ ...current, tab: value }))} className="min-h-0 flex-1">
          <TabsList className="flex-wrap">
            {TABS.map((tab) => (
              <TabsTrigger key={tab.id} value={tab.id}>
                {tab.label}
              </TabsTrigger>
            ))}
          </TabsList>
          <div className="pt-3">
            <TabsContent value="timeline">
              <TimelinePanel key={`${workspace.namespace}/${workspace.repo}`} workspace={workspace} onOpenCommit={(hash) => open({ repo: workspace.repo, tab: "commits", commit: hash })} />
            </TabsContent>
            <TabsContent value="dream">
              <DreamPanel
                key={`${workspace.namespace}/${workspace.repo}`}
                workspace={workspace}
                canWrite={canWrite}
                claude={session.claude}
                onReview={(base, head) => open({ repo: workspace.repo, tab: "compare", base, head, compareMode: "branch" })}
              />
            </TabsContent>
            <TabsContent value="forks">
              <ForksPanel key={`${workspace.namespace}/${workspace.repo}`} workspace={workspace} canWrite={canWrite} onOpenRepo={(repo) => open({ repo })} />
            </TabsContent>
            <TabsContent value="retro">
              <RetroPanel key={`${workspace.namespace}/${workspace.repo}`} workspace={workspace} canWrite={canWrite} />
            </TabsContent>
            <TabsContent value="health">
              <HealthPanel key={`${workspace.namespace}/${workspace.repo}`} workspace={workspace} canWrite={canWrite} onOpenFile={openFile} />
            </TabsContent>
            <TabsContent value="connections">
              <ConnectionsPanel key={`${workspace.namespace}/${workspace.repo}`} workspace={workspace} onOpenFile={openFile} />
            </TabsContent>
            <TabsContent value="browse">
              <div className="h-[78dvh] min-h-[560px]">
                <RepositoryBrowser
                  key={`${workspace.namespace}/${browseRepo}:${place.jump}:${user.id}`}
                  namespace={workspace.namespace}
                  repo={browseRepo}
                  initialLocation={place.location}
                  rawUrls
                  onLocationChange={(location) => location && setPlace((current) => ({ ...current, location }))}
                />
              </div>
            </TabsContent>
            <TabsContent value="activity">
              <ActivityPanel />
            </TabsContent>
            <TabsContent value="access">
              {isGardenUserId(user.id) && <GardenAccess key={user.id} user={user.id} userName={user.name} />}
            </TabsContent>
          </div>
        </Tabs>
      </section>
    </main>
  );
}
