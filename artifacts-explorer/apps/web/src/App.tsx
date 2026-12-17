import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { ArtifactsProvider, useRepos } from "@cloudflare/artifacts/react";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Button, buttonVariants } from "@workspace/ui/components/button";
import { TriangleAlertIcon } from "@workspace/ui/components/icons";
import { Input } from "@workspace/ui/components/input";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group";
import { DEFAULT_FIXTURE_REPO } from "../shared/fixtures";
import { AccessChecks } from "./components/access-checks";
import { BranchCompare } from "./components/branch-compare";
import { formatLocation, parseLocation, type ArtifactsLocation } from "./components/kumo/artifacts/artifacts";
import { Overview } from "./components/overview";
import { RepositoryBrowser } from "./components/repository-browser";
import { RequestLogPanel } from "./components/request-log-panel";
import { SetupGuide } from "./components/setup-guide";
import {
  FIXTURE_BASE_URL,
  FIXTURE_NAMESPACE,
  LIVE_BASE_URL,
  browserFixtureClient,
  isModeId,
  modes,
  type ModeId,
} from "./lib/modes";
import { loggingFetch } from "./lib/request-log";
import { useSession, type SessionInfo } from "./lib/session";

interface Place {
  mode: ModeId;
  location: ArtifactsLocation | null;
  /** Bumped to remount the block at `location` (a jump from outside the block). */
  jump: number;
}

function readPlace(): Place {
  const mode = new URLSearchParams(window.location.search).get("mode");
  const location = parseLocation(window.location.hash);
  return { mode: isModeId(mode) ? mode : "browser", location, jump: 0 };
}

function writeUrl(mode: ModeId, location: ArtifactsLocation | null) {
  const query = mode === "browser" ? "" : `?mode=${mode}`;
  const hash = location ? `#${formatLocation(location)}` : "";
  window.history.replaceState(null, "", `${window.location.pathname}${query}${hash}`);
}

export function App() {
  const [place, setPlace] = useState<Place>(readPlace);
  const { session, error: sessionError, signIn } = useSession();
  const repo = place.location?.repo || DEFAULT_FIXTURE_REPO;

  useEffect(() => writeUrl(place.mode, place.location), [place.mode, place.location]);

  // A pasted link or a hand-edited hash moves the block there.
  useEffect(() => {
    const follow = () =>
      setPlace((current) => {
        const location = parseLocation(window.location.hash);
        if (formatLocation(location) === formatLocation(current.location)) return current;
        return { ...current, location, jump: current.jump + 1 };
      });
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  const openLocation = useCallback((location: ArtifactsLocation) => {
    setPlace((current) => ({ ...current, location, jump: current.jump + 1 }));
  }, []);
  const followBlock = useCallback((location: ArtifactsLocation | null) => {
    if (location) setPlace((current) => ({ ...current, location }));
  }, []);
  const setMode = (mode: ModeId) => setPlace((current) => ({ ...current, mode, jump: current.jump + 1 }));

  const mode = modes.find((item) => item.id === place.mode) ?? modes[0]!;
  const namespace = place.mode === "live" ? (session?.live.namespace ?? "default") : FIXTURE_NAMESPACE;
  const fixtureViewer = session?.fixture.viewer ?? null;

  return (
    <div className="flex min-h-dvh flex-col bg-background text-foreground lg:h-dvh">
      <header className="flex flex-col gap-3 border-b border-border px-4 py-3 lg:flex-row lg:items-center lg:gap-6">
        <div className="min-w-0">
          <h1 className="text-lg font-semibold text-title">Artifacts Explorer</h1>
          <p className="text-xs text-muted-foreground">Git repositories on Cloudflare, read through the Artifacts SDK and the Kumo Artifacts block.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 lg:ml-auto">
          <a href="/garden" className={buttonVariants({ variant: "outline", size: "sm" })}>
            Memory Garden
          </a>
          <ToggleGroup
            value={[place.mode]}
            onValueChange={(value) => {
              const next = value[0];
              if (isModeId(next)) setMode(next);
            }}
            variant="outline"
            size="sm"
            aria-label="Data source"
          >
            {modes.map((item) => (
              <ToggleGroupItem key={item.id} value={item.id}>
                {item.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          {place.mode === "worker" && session && (
            <NativeSelect
              size="sm"
              aria-label="Fixture user"
              value={fixtureViewer?.id ?? ""}
              onChange={(event) => void signIn(event.target.value || null)}
            >
              <NativeSelectOption value="">Signed out</NativeSelectOption>
              {session.fixture.users.map((user) => (
                <NativeSelectOption key={user.id} value={user.id}>
                  {user.name} ({user.role})
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </div>
      </header>

      <ModeProvider mode={place.mode} session={session}>
        <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-[minmax(0,1fr)_400px]">
          <section className="flex min-h-0 min-w-0 flex-col gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="secondary">{mode.label}</Badge>
              <span className="text-xs text-muted-foreground">{mode.summary}</span>
              <RepoPicker
                key={`${place.mode}:${repo}`}
                repo={repo}
                namespace={namespace}
                onChange={(next) => openLocation({ repo: next })}
              />
            </div>
            <ModeNotice mode={place.mode} session={session} sessionError={sessionError} />
            <div className="h-[78dvh] min-h-[560px] lg:h-auto lg:min-h-0 lg:flex-1">
              <RepositoryBrowser
                key={`${place.mode}:${repo}:${place.jump}:${viewerKey(place.mode, session)}`}
                namespace={namespace}
                repo={repo}
                initialLocation={place.location}
                rawUrls={place.mode !== "browser"}
                onLocationChange={followBlock}
              />
            </div>
          </section>

          <aside className="flex min-h-0 flex-col rounded-xl bg-panel p-3">
            <Tabs defaultValue="overview" className="min-h-0 flex-1">
              <TabsList className="w-full">
                <TabsTrigger value="overview">Overview</TabsTrigger>
                <TabsTrigger value="branches">Branches</TabsTrigger>
                <TabsTrigger value="requests">Requests</TabsTrigger>
                <TabsTrigger value="access">Access</TabsTrigger>
                <TabsTrigger value="setup">Setup</TabsTrigger>
              </TabsList>
              <div className="min-h-0 flex-1 overflow-y-auto px-1 pt-2">
                <TabsContent value="overview">
                  <Overview onOpen={openLocation} />
                </TabsContent>
                <TabsContent value="branches">
                  <BranchCompare key={`${place.mode}:${repo}`} repo={repo} onOpen={openLocation} />
                </TabsContent>
                <TabsContent value="requests">
                  <RequestLogPanel />
                </TabsContent>
                <TabsContent value="access">
                  <AccessChecks key={fixtureViewer?.id ?? "signed-out"} viewer={fixtureViewer} liveConfigured={session?.live.configured ?? false} />
                </TabsContent>
                <TabsContent value="setup">
                  <SetupGuide liveConfigured={session?.live.configured ?? false} />
                </TabsContent>
              </div>
            </Tabs>
          </aside>
        </main>
      </ModeProvider>
    </div>
  );
}

/** Who the current mode reads as; a change remounts the block so it never shows the last viewer's state. */
function viewerKey(mode: ModeId, session: SessionInfo | null): string {
  if (!session) return "loading";
  if (mode === "worker") return session.fixture.viewer?.id ?? "signed-out";
  if (mode === "live") return session.live.viewer?.id ?? "signed-out";
  return "browser";
}

/** One SDK provider per data source, keyed to the current user so a sign-in never shows another user's cache. */
function ModeProvider({ mode, session, children }: { mode: ModeId; session: SessionInfo | null; children: ReactNode }) {
  if (mode === "browser") {
    return (
      <ArtifactsProvider client={browserFixtureClient} namespace={FIXTURE_NAMESPACE} sessionKey="browser-fixture">
        {children}
      </ArtifactsProvider>
    );
  }
  if (mode === "worker") {
    return (
      <ArtifactsProvider
        config={{ baseUrl: FIXTURE_BASE_URL, fetch: loggingFetch }}
        namespace={FIXTURE_NAMESPACE}
        sessionKey={viewerKey("worker", session)}
      >
        {children}
      </ArtifactsProvider>
    );
  }
  return (
    <ArtifactsProvider
      config={{ baseUrl: LIVE_BASE_URL, fetch: loggingFetch }}
      namespace={session?.live.namespace ?? "default"}
      sessionKey={viewerKey("live", session)}
    >
      {children}
    </ArtifactsProvider>
  );
}

function ModeNotice({ mode, session, sessionError }: { mode: ModeId; session: SessionInfo | null; sessionError: string | null }) {
  if (sessionError) {
    return (
      <Alert variant="destructive">
        <TriangleAlertIcon />
        <AlertTitle>The Worker did not answer</AlertTitle>
        <AlertDescription>{sessionError}. Browser fixture mode still works.</AlertDescription>
      </Alert>
    );
  }
  if (mode === "worker" && session && !session.fixture.viewer) {
    return (
      <Alert>
        <TriangleAlertIcon />
        <AlertTitle>Signed out</AlertTitle>
        <AlertDescription>Every read answers 401. Choose Maya or Guest above to sign in to the Worker fixture.</AlertDescription>
      </Alert>
    );
  }
  if (mode === "live" && session && !session.live.configured) {
    return (
      <Alert>
        <TriangleAlertIcon />
        <AlertTitle>Live access is off</AlertTitle>
        <AlertDescription>
          The Worker refuses /api/artifacts until Cloudflare Access and a reader list are configured. See the Setup tab.
        </AlertDescription>
      </Alert>
    );
  }
  return null;
}

function RepoPicker({ repo, namespace, onChange }: { repo: string; namespace: string; onChange: (repo: string) => void }) {
  const [draft, setDraft] = useState(repo);
  const repos = useRepos({ namespace, limit: 50 });
  const listId = `repos-${namespace}`;
  function submit(event: FormEvent) {
    event.preventDefault();
    const next = draft.trim();
    if (next && next !== repo) onChange(next);
  }
  return (
    <form onSubmit={submit} className="flex items-center gap-1.5 sm:ml-auto">
      <label htmlFor="repo-input" className="text-xs text-muted-foreground">
        Repository
      </label>
      <Input
        id="repo-input"
        className="h-7 w-56 font-mono text-xs"
        value={draft}
        list={listId}
        onChange={(event) => setDraft(event.target.value)}
        spellCheck={false}
        autoComplete="off"
      />
      <datalist id={listId}>
        {repos.data?.items.map((item) => (
          <option key={item.name} value={item.name} />
        ))}
      </datalist>
      <Button size="sm" variant="secondary" type="submit" disabled={!draft.trim() || draft.trim() === repo}>
        Open
      </Button>
    </form>
  );
}
