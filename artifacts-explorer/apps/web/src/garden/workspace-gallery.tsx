import { useState, type FormEvent } from "react";
import { useCreateFromTemplate, useForkRepo, useReposAcross } from "@cloudflare/artifacts/react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { Input } from "@workspace/ui/components/input";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Spinner } from "@workspace/ui/components/spinner";
import { toast } from "@workspace/ui/components/toast";
import { STARTER_REPO } from "../../shared/garden/seed";
import { GARDEN_NAMESPACES, REPO_NAME } from "../../shared/garden/users";
import { gardenFetch, postAction, useLive, type GardenSession, type Workspace } from "./garden-data";

/** Templates for "create from template". Any public GitHub repository works; the app keeps its own list. */
const TEMPLATES = [
  { id: "hello-world", label: "github.com/octocat/Hello-World", url: "https://github.com/octocat/Hello-World" },
];

interface GalleryProps {
  session: GardenSession;
  selected: Workspace | null;
  onSelect: (workspace: Workspace) => void;
}

export function WorkspaceGallery({ session, selected, onSelect }: GalleryProps) {
  const user = session.user!;
  // All three namespaces on purpose: the ones this user has no grant for come back in `errors`.
  const repos = useReposAcross({ scope: [...GARDEN_NAMESPACES], limit: 50, sort: "name" });
  const access = (namespace: string, repo: string) =>
    user.grants.find((grant) => grant.namespace === namespace && (grant.repo === "*" || grant.repo === repo))?.access ?? null;
  const items = repos.data?.items ?? [];

  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="font-semibold text-title">Workspaces</h2>
        <span className="text-xs text-muted-foreground">listReposAcross, filtered for {user.name}</span>
      </div>
      {repos.isLoading && <Spinner />}
      {repos.data && items.length === 0 && <SeedPrompt />}
      <ul className="flex flex-col gap-1.5" aria-label="Workspaces">
        {items.map((item) => {
          const isSelected = selected?.namespace === item.namespace && selected.repo === item.name;
          const level = access(item.namespace, item.name);
          const fork = item.source?.startsWith("artifacts:") ? item.source.split("/").pop() : null;
          return (
            <li key={`${item.namespace}/${item.name}`}>
              <button
                type="button"
                onClick={() => onSelect({ namespace: item.namespace, repo: item.name })}
                aria-current={isSelected ? "true" : undefined}
                className="flex w-full cursor-pointer flex-col gap-1 rounded-lg bg-background px-3 py-2 text-left transition-colors hover:bg-chip aria-current:bg-chip"
              >
                <span className="flex items-center gap-1.5">
                  <span className="min-w-0 truncate font-mono text-xs text-title">{item.name}</span>
                  <Badge variant={level === "write" ? "secondary" : "outline"} className="ml-auto shrink-0">
                    {level === "write" ? "Write" : "Read"}
                  </Badge>
                </span>
                <span className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                  {item.namespace}
                  {item.name === STARTER_REPO && <Badge variant="outline">Template</Badge>}
                  {fork && <Badge variant="outline">Fork of {fork}</Badge>}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {repos.data?.errors.map((error) => (
        <p key={error.namespace} className="text-xs text-muted-foreground" data-namespace-error={error.namespace}>
          {error.namespace}: {error.error.status} {error.error.message}
        </p>
      ))}
      <CreateWorkspace session={session} onCreated={onSelect} />
    </div>
  );
}

function SeedPrompt() {
  const { afterWrite } = useLive();
  const [busy, setBusy] = useState(false);
  async function seed() {
    setBusy(true);
    try {
      await gardenFetch("/api/garden/seed", { method: "POST" });
      afterWrite({ namespace: "memory-maya", repo: "checkout-app" });
      toast.add({ title: "Seeded three workspaces", description: "About 30 agent sessions each, pushed through git with minted tokens." });
    } catch (error) {
      toast.add({ title: "Seeding failed", description: String(error) });
    } finally {
      setBusy(false);
    }
  }
  return (
    <Empty>
      <EmptyHeader>
        <EmptyTitle>No workspace memory yet</EmptyTitle>
        <EmptyDescription>Seed three workspaces into the local simulator: about 90 agent sessions with mistakes, contradictions and a messy dream branch.</EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button onClick={seed} disabled={busy}>
          {busy ? <Spinner /> : null}
          Seed demo workspaces
        </Button>
      </EmptyContent>
    </Empty>
  );
}

function CreateWorkspace({ session, onCreated }: { session: GardenSession; onCreated: (workspace: Workspace) => void }) {
  const user = session.user!;
  const home = `memory-${user.id}`;
  const { afterWrite } = useLive();
  const [name, setName] = useState("");
  const [source, setSource] = useState<"starter" | string>("starter");
  const fork = useForkRepo({ namespace: home, repo: STARTER_REPO });
  const fromTemplate = useCreateFromTemplate({ namespace: home });
  const busy = fork.isPending || fromTemplate.isPending;
  const valid = REPO_NAME.test(name);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid) return;
    const workspace = { namespace: home, repo: name };
    try {
      if (source === "starter") {
        await fork.mutate({ name, description: `Workspace memory for ${user.name}` });
      } else {
        const template = TEMPLATES.find((item) => item.id === source)!;
        await fromTemplate.mutate({ repo: name, template: { url: template.url } });
        // The import brings the template's files; a first agent session then records its log on top.
        await postAction(workspace, "session");
      }
      afterWrite(workspace);
      setName("");
      onCreated(workspace);
      toast.add({ title: `Created ${home}/${name}`, description: source === "starter" ? "Forked from starter-memory with forkRepo." : "Imported with createFromTemplate, then a first agent session wrote its log." });
    } catch (error) {
      toast.add({ title: "Could not create the workspace", description: String((error as Error).message ?? error) });
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2 rounded-lg bg-background p-3">
      <span className="text-xs font-medium text-title">New workspace in {home}</span>
      <Input aria-label="Workspace name" placeholder="mobile-app" value={name} onChange={(event) => setName(event.target.value.toLowerCase())} className="font-mono text-xs" />
      <NativeSelect size="sm" aria-label="Start from" value={source} onChange={(event) => setSource(event.target.value)}>
        <NativeSelectOption value="starter">Fork starter-memory (forkRepo)</NativeSelectOption>
        {TEMPLATES.map((template) => (
          <NativeSelectOption key={template.id} value={template.id}>
            Import {template.label} (createFromTemplate)
          </NativeSelectOption>
        ))}
      </NativeSelect>
      <Button type="submit" size="sm" variant="secondary" disabled={!valid || busy}>
        {busy ? <Spinner /> : null}
        {fromTemplate.phase === "importing" ? "Importing…" : "Create workspace"}
      </Button>
    </form>
  );
}
