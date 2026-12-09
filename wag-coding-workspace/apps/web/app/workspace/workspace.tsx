"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useChat } from "@ai-sdk/react";
import { MultiFileDiff } from "@pierre/diffs/react";
import { DefaultChatTransport, type UIMessage } from "ai";
import { Suspense, useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import type { Audit, Identity } from "@wag-workspace/workload";
import type { Change } from "@wag-workspace/workspace";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar";
import { Badge } from "@workspace/ui/components/badge";
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble";
import { Button } from "@workspace/ui/components/button";
import { CodeBlock, CodeBlockActions, CodeBlockContent, CodeBlockCopyButton, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@workspace/ui/components/collapsible";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@workspace/ui/components/dialog";
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@workspace/ui/components/empty";
import { Field, FieldLabel } from "@workspace/ui/components/field";
import { ArrowRightIcon, ArrowUpIcon, BadgeCheckIcon, BookOpenIcon, BotIcon, CheckIcon, ChevronDownIcon, CircleHelpIcon, FileIcon, FolderIcon, HistoryIcon, HouseIcon, PenIcon, PlusIcon, SettingsIcon, TerminalIcon, XIcon } from "@workspace/ui/components/icons";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from "@workspace/ui/components/input-group";
import { Item, ItemContent, ItemDescription, ItemGroup, ItemMedia, ItemTitle } from "@workspace/ui/components/item";
import { Message, MessageContent, MessageGroup, MessageHeader } from "@workspace/ui/components/message";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select";
import { defaultFreeModel, freeModels, isFreeModel, type FreeModel } from "../../lib/free-models";
import { Separator } from "@workspace/ui/components/separator";
import { Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader, SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger, useSidebar } from "@workspace/ui/components/sidebar";
import { Spinner } from "@workspace/ui/components/spinner";
import { Switch } from "@workspace/ui/components/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { Trace, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace";

type Snapshot = {
  identity: Identity;
  allowed: string[];
  paths: string[];
  changes: Change[];
  audit: Audit[];
  mode: "demo" | "live";
  model?: FreeModel;
};
type Panel = "Identity" | "Files" | "Changes" | "Activity";
type Thread = { id: string; title: string; messages: UIMessage[] };
const starter: Thread = { id: "starter", title: "New session", messages: [] };
const actions = [
  { icon: BookOpenIcon, label: "Explain the codebase", prompt: "Explain the codebase and describe how the files fit together." },
  { icon: FileIcon, label: "Write a test", prompt: "Write a test that checks multiple names in the greeting function." },
  { icon: PenIcon, label: "Refactor a function", prompt: "Refactor the greeting function to handle whitespace and empty names." },
];
const tabs = ["Identity", "Files", "Changes", "Activity"] as const;
const scopes = ["workspace:read", "workspace:write"] as const;
const transport = new DefaultChatTransport({
  prepareSendMessagesRequest: ({ body, messages }) => ({
    body: {
      model: body?.model,
      messages: messages.flatMap(({ id, role, parts }) => {
        const text = parts.filter(part => part.type === "text");
        return text.length ? [{ id, role, parts: text }] : [];
      }),
    },
  }),
});

export function CodingWorkspace() {
  return (
    <SidebarProvider className="md:h-svh" style={{ "--sidebar-width": "14rem" } as CSSProperties}>
      <Suspense fallback={<div role="status" className="p-4 text-sm text-muted-foreground">Loading workspace…</div>}>
        <WorkspaceRoute />
      </Suspense>
    </SidebarProvider>
  );
}

function WorkspaceRoute() {
  const panel = useSearchParams().get("panel");
  const initialPanel = panel === "Files" || panel === "Changes" || panel === "Activity" ? panel : "Identity";
  return <Workspace initialPanel={initialPanel} />;
}

function Workspace({ initialPanel }: { initialPanel: Panel }) {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [panel, setPanel] = useState<Panel>(initialPanel);
  const [dialog, setDialog] = useState<"settings" | "help" | null>(null);
  const [threads, setThreads] = useState<Thread[]>([starter]);
  const [selected, setSelected] = useState(starter.id);
  const [notice, setNotice] = useState("");
  const [running, setRunning] = useState(false);
  const inspector = useRef<HTMLElement>(null);
  const { isMobile, setOpenMobile } = useSidebar();
  const thread = threads.find(item => item.id === selected) ?? starter;

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/session", { cache: "no-store" });
      if (!response.ok) throw new Error();
      setSnapshot(await response.json() as Snapshot);
      setNotice("");
    } catch {
      setNotice("Could not load the workspace. Try refreshing the page.");
    }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);

  const remember = useCallback((id: string, messages: UIMessage[]) => {
    const first = messages.find(message => message.role === "user")?.parts.find(part => part.type === "text");
    setThreads(current => current.map(item => item.id === id ? { ...item, title: first?.text ?? "New session", messages } : item));
  }, []);

  function newSession() {
    const next = { id: crypto.randomUUID(), title: "New session", messages: [] };
    setThreads(current => [next, ...current.filter(item => item.messages.length)]);
    setSelected(next.id);
    setOpenMobile(false);
    if (isMobile) window.scrollTo(0, 0);
  }

  useEffect(() => {
    if (initialPanel !== "Identity" && isMobile) inspector.current?.scrollIntoView();
  }, [initialPanel, isMobile]);

  function showPanel(next: Panel) {
    setPanel(next);
    setOpenMobile(false);
    if (isMobile) inspector.current?.scrollIntoView();
  }

  return <>
    <Sidebar variant="inset">
      <SidebarHeader className="gap-3 px-3 pt-4">
        <div className="flex items-center gap-2 px-2 text-sm font-semibold text-title"><TerminalIcon className="size-4" /> WAG Coding Workspace</div>
        <Button onClick={newSession} disabled={running}><PlusIcon /> New session</Button>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Workspace</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {([{ id: "Identity", icon: BadgeCheckIcon }, { id: "Files", icon: FolderIcon }, { id: "Activity", icon: HistoryIcon }] as const).map(({ id, icon: Icon }) =>
                <SidebarMenuItem key={id}><SidebarMenuButton isActive={panel === id} onClick={() => showPanel(id)}><Icon /><span>{id}</span></SidebarMenuButton></SidebarMenuItem>
              )}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel>Sessions</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {threads.map(item => <SidebarMenuItem key={item.id}>
                <SidebarMenuButton isActive={selected === item.id} disabled={running && item.id !== selected} onClick={() => { setSelected(item.id); setOpenMobile(false); if (isMobile) window.scrollTo(0, 0); }}>
                  <span>{item.title}</span>
                </SidebarMenuButton>
              </SidebarMenuItem>)}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter className="px-3 pb-3">
        <SidebarMenu>
          <SidebarMenuItem><SidebarMenuButton render={<Link href="/" />}><HouseIcon /><span>Home and guide</span></SidebarMenuButton></SidebarMenuItem>
          <SidebarMenuItem><SidebarMenuButton onClick={() => { setOpenMobile(false); setDialog("help"); }}><CircleHelpIcon /><span>About this workspace</span></SidebarMenuButton></SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
    </Sidebar>
    <SidebarInset className="min-w-0 md:min-h-0 md:overflow-hidden">
      <header className="flex min-h-12 items-center justify-between gap-2 border-b border-border px-3 py-2 sm:px-4">
        <div className="flex min-w-0 items-center gap-2">
          <SidebarTrigger aria-label="Toggle sidebar" />
          <Separator orientation="vertical" className="h-4" />
          <span className="truncate text-sm font-semibold text-title">Starter Kit</span>
        </div>
        <Button variant="outline" size="sm" onClick={() => setDialog("settings")}><SettingsIcon /> Permissions</Button>
      </header>
      {notice && <Alert variant="destructive" className="m-3 w-auto"><AlertDescription>{notice}</AlertDescription></Alert>}
      <div className="grid min-h-0 flex-1 md:grid-cols-[minmax(0,1fr)_minmax(17rem,23rem)]">
        <Conversation key={thread.id} thread={thread} ready={!!snapshot} mode={snapshot?.mode} model={snapshot?.model}
          remember={remember} refresh={refresh} setRunning={setRunning} onReview={() => showPanel("Changes")} />
        <aside ref={inspector} aria-label="Agent controls" className="min-h-0 min-w-0 overflow-auto border-t border-border p-3 sm:p-4 md:border-t-0 md:border-l">
          <Inspector panel={panel} setPanel={setPanel} snapshot={snapshot} onSettings={() => setDialog("settings")} refresh={refresh} update={setSnapshot} />
        </aside>
      </div>
    </SidebarInset>
    {dialog && <Settings help={dialog === "help"} snapshot={snapshot} close={() => setDialog(null)} update={setSnapshot} />}
  </>;
}

function Conversation({ thread, ready, mode, model, remember, refresh, setRunning, onReview }: {
  thread: Thread; ready: boolean; mode?: Snapshot["mode"]; model?: FreeModel; remember: (id: string, messages: UIMessage[]) => void;
  refresh: () => Promise<void>; setRunning: (value: boolean) => void; onReview: () => void;
}) {
  const [input, setInput] = useState("");
  const [modelChoice, setModelChoice] = useState<FreeModel>();
  const selectedModel = modelChoice ?? model ?? defaultFreeModel;
  const end = useRef<HTMLDivElement>(null);
  const { messages, sendMessage, status, stop, error } = useChat({
    id: thread.id, messages: thread.messages, transport,
    onFinish: ({ messages }) => { remember(thread.id, messages); void refresh(); },
    onError: () => { void refresh(); },
  });
  const busy = status === "streaming" || status === "submitted";
  useEffect(() => { setRunning(busy); }, [busy, setRunning]);
  useEffect(() => { if (messages.length) end.current?.scrollIntoView({ block: "nearest" }); }, [messages]);

  function submit(text: string) {
    if (!text.trim() || !ready || busy) return;
    setInput("");
    void sendMessage({ text: text.trim() }, { body: mode === "live" ? { model: selectedModel } : undefined });
  }

  return <section aria-label="Conversation" className="flex min-h-[calc(100svh-3rem)] min-w-0 flex-col md:min-h-0">
    <div className="flex min-h-0 flex-1 flex-col md:overflow-auto">
      {!messages.length ? <div className="mx-auto my-auto w-full max-w-xl px-5 py-10 sm:px-8">
        <div className="mb-6">
          <div className="mb-3 flex size-10 items-center justify-center rounded-lg bg-panel"><TerminalIcon className="size-5" /></div>
          <h1 className="text-2xl font-semibold tracking-tight text-title">What are you working on?</h1>
          <p className="mt-1 text-base text-muted-foreground sm:text-sm">Explore the starter project or ask the agent to propose an edit.</p>
        </div>
        <ItemGroup className="gap-1">
          {actions.map(({ icon: Icon, label, prompt }) => <Item key={label} size="sm" variant="muted" render={<button type="button" disabled={!ready} onClick={() => submit(prompt)} />} className="w-full text-left disabled:opacity-50">
            <ItemMedia variant="icon"><Icon /></ItemMedia>
            <ItemContent><ItemTitle>{label}</ItemTitle></ItemContent>
            <ArrowRightIcon className="size-4 text-faint" />
          </Item>)}
        </ItemGroup>
      </div> : <MessageGroup className="mx-auto w-full max-w-3xl gap-5 px-4 py-6 sm:px-6">
        {messages.map(message => <Message key={message.id} align={message.role === "user" ? "end" : "start"}>
          <MessageContent>
            <MessageHeader>{message.role === "assistant" ? "Coding Agent" : "You"}</MessageHeader>
            {message.parts.map((part, index) => {
              if (part.type === "text") return <Bubble key={index} variant={message.role === "user" ? "secondary" : "ghost"}><BubbleContent>
                <p className="whitespace-pre-wrap">{part.text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((text, i) => text.startsWith("**") && text.endsWith("**") ? <strong key={i}>{text.slice(2, -2)}</strong> : text.startsWith("`") && text.endsWith("`") ? <code key={i}>{text.slice(1, -1)}</code> : text)}</p>
              </BubbleContent></Bubble>;
              if (part.type === "tool-proposeChange") return <Button key={index} className="self-start" variant="outline" onClick={onReview}><FileIcon /> Review changes</Button>;
              if (part.type.startsWith("tool-")) return <Trace key={index}><TraceLine><TraceIcon><TerminalIcon /></TraceIcon><TraceTitle>{part.type.slice(5).replace(/([a-z])([A-Z])/g, "$1 $2")}</TraceTitle></TraceLine></Trace>;
              return null;
            })}
          </MessageContent>
        </Message>)}
        {busy && <Trace><TraceLine status="running"><TraceIcon><Spinner /></TraceIcon><TraceTitle>Agent is working…</TraceTitle></TraceLine></Trace>}
        {error && <Alert variant="destructive"><AlertDescription>{error.message}</AlertDescription></Alert>}
        <div ref={end} />
      </MessageGroup>}
    </div>
    <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6">
      <form onSubmit={event => { event.preventDefault(); submit(input); }}>
        <InputGroup className="min-h-12 items-end rounded-xl bg-background px-1.5 py-1 has-disabled:bg-background has-disabled:opacity-100 dark:has-disabled:bg-background">
          <InputGroupTextarea
            aria-label="Message the coding agent"
            placeholder="Describe a coding task…"
            rows={1}
            className="max-h-32 min-h-9 min-w-0 overflow-y-auto"
            value={input}
            maxLength={10000}
            onChange={event => setInput(event.target.value)}
            onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit(input);
              }
            }}
          />
          <InputGroupAddon align="inline-end" className="shrink-0 gap-1.5 p-0.5 sm:gap-2">
            {mode === "live" ? <Select value={selectedModel} disabled={busy} onValueChange={value => { if (isFreeModel(value)) setModelChoice(value); }}>
              <SelectTrigger aria-label="Free OpenRouter model" size="sm" className="max-w-28 sm:max-w-none">
                <SelectValue>{freeModels[selectedModel]}</SelectValue>
              </SelectTrigger>
              <SelectContent align="end" className="min-w-44">
                {Object.entries(freeModels).map(([id, label]) => <SelectItem key={id} value={id}>{label}</SelectItem>)}
              </SelectContent>
            </Select> : <Badge variant="secondary">Demo model</Badge>}
            {busy ? <InputGroupButton size="icon-sm" variant="default" aria-label="Stop run" onClick={() => { void stop(); void refresh(); }}><XIcon /></InputGroupButton> :
              <InputGroupButton size="icon-sm" type="submit" variant="default" disabled={!input.trim() || !ready} aria-label="Send message"><ArrowUpIcon /></InputGroupButton>}
          </InputGroupAddon>
        </InputGroup>
      </form>
      <p className="mt-2 text-center text-xs text-faint">File changes require your approval.</p>
    </div>
  </section>;
}

function Inspector({ panel, setPanel, snapshot, onSettings, refresh, update }: {
  panel: Panel; setPanel: (value: Panel) => void; snapshot?: Snapshot; onSettings: () => void;
  refresh: () => Promise<void>; update: (value: Snapshot) => void;
}) {
  const [file, setFile] = useState("");
  const [source, setSource] = useState("");
  const [fileStatus, setFileStatus] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [saving, setSaving] = useState(false);
  const audit = snapshot?.audit ?? [];
  const allowed = snapshot?.allowed ?? [];
  const pending = snapshot?.changes ?? [];

  useEffect(() => {
    if (!file || panel !== "Files") return;
    const controller = new AbortController();
    fetch("/api/workspace?path=" + encodeURIComponent(file), { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error();
      setSource((await response.json()).contents);
      setFileStatus("");
    }).catch(() => { if (!controller.signal.aborted) setFileStatus("Could not load this file."); });
    return () => controller.abort();
  }, [file, panel, snapshot]);

  async function review(change: Change, apply: boolean) {
    setSaving(true);
    setReviewError("");
    try {
      const response = await fetch("/api/changes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: change.id, apply }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      update(data);
    } catch (error) {
      await refresh();
      setReviewError(error instanceof Error ? error.message : "Could not review the change.");
    } finally { setSaving(false); }
  }

  return <Tabs value={panel} onValueChange={value => setPanel(value as Panel)}>
    <h2 className="mb-1 text-lg font-semibold text-title">Agent controls</h2>
    <TabsList aria-label="Agent controls" className="w-full">
      {tabs.map(tab => <TabsTrigger key={tab} value={tab}>{tab}{tab === "Changes" && pending.length > 0 && <span className="rounded-full bg-warning-muted px-1.5 text-xs text-warning tabular-nums">{pending.length}</span>}</TabsTrigger>)}
    </TabsList>
    <TabsContent value="Identity" className="mt-4 space-y-4">
      <Item variant="muted" size="sm">
        <ItemMedia><Avatar><AvatarFallback><BotIcon className="size-4" /></AvatarFallback></Avatar></ItemMedia>
        <ItemContent><ItemTitle>{snapshot?.identity.name ?? "Coding Agent"}</ItemTitle><ItemDescription>Coding workload</ItemDescription></ItemContent>
        <Badge variant="secondary" className={allowed.length ? "bg-success-muted text-success" : undefined}>{snapshot ? allowed.length ? "Active" : "Revoked" : "Loading"}</Badge>
      </Item>
      <dl className="grid grid-cols-[1fr_auto] items-center gap-x-2 gap-y-2 px-1 text-sm">
        <dt className="text-muted-foreground">Subject</dt><dd className="text-right" title={snapshot?.identity.id}>{snapshot ? <code>{snapshot.identity.id.slice(0, 8)}…</code> : "—"}</dd>
        <dt className="text-muted-foreground">Grant type</dt><dd className="text-right">JWT bearer</dd>
        <dt className="text-muted-foreground">Grant lifetime</dt><dd className="text-right">60 seconds</dd>
      </dl>
      <Separator />
      <div>
        <div className="mb-2 flex items-center justify-between gap-2"><h3 className="text-sm font-semibold">Permission scopes</h3><Button variant="ghost" size="xs" onClick={onSettings}>Manage</Button></div>
        <ItemGroup className="gap-1">
          {scopes.map(scope => <Item key={scope} size="sm" variant="muted"><ItemContent><ItemTitle><code>{scope}</code></ItemTitle></ItemContent>
            <span className="sr-only">{allowed.includes(scope) ? "Allowed" : "Denied"}</span>
            {allowed.includes(scope) ? <CheckIcon className="size-4 text-success" aria-hidden="true" /> : <XIcon className="size-4 text-faint" aria-hidden="true" />}
          </Item>)}
        </ItemGroup>
      </div>
      <Alert className="border-destructive/20 bg-destructive-muted text-destructive">
        <BadgeCheckIcon />
        <AlertTitle>Workload Authorization Grant (WAG)</AlertTitle>
        <AlertDescription className="text-foreground">The agent exchanges a signed 60-second grant for a scoped access token. Open Activity to see the exchange and the file action it allowed.</AlertDescription>
      </Alert>
    </TabsContent>
    <TabsContent value="Files" className="mt-4 space-y-3">
      <ItemGroup className="gap-1">
        {snapshot?.paths.map(path => <Item variant={file === path ? "muted" : "default"} size="sm" key={path} className="w-full text-left" render={<button aria-pressed={file === path} disabled={file === path} onClick={() => { setFileStatus("Loading file…"); setSource(""); setFile(path); }} />}>
          <ItemMedia variant="icon"><FileIcon /></ItemMedia><ItemContent><ItemTitle className="break-all">{path}</ItemTitle></ItemContent>
        </Item>)}
      </ItemGroup>
      {file && (fileStatus ? <p role="status" className="text-sm text-muted-foreground">{fileStatus}</p> :
        <CodeBlock size="sm"><CodeBlockHeader><CodeBlockTitle>{file}</CodeBlockTitle><CodeBlockActions><CodeBlockCopyButton value={source} /></CodeBlockActions></CodeBlockHeader><CodeBlockContent>{source}</CodeBlockContent></CodeBlock>)}
    </TabsContent>
    <TabsContent value="Changes" className="mt-4 space-y-3">
      {reviewError && <Alert variant="destructive"><AlertDescription>{reviewError}</AlertDescription></Alert>}
      {!pending.length && <EmptyPanel icon={FileIcon} title="No changes to review" description="Proposed edits will appear here for approval." />}
      {pending.map(change => <Collapsible key={change.id} className="space-y-2">
        <CollapsibleTrigger render={<Button variant="secondary" className="w-full justify-between" />}><span className="truncate">{change.path}</span><ChevronDownIcon /></CollapsibleTrigger>
        <CollapsibleContent><ChangeDiff change={change} /></CollapsibleContent>
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="outline" disabled={saving} onClick={() => void review(change, false)}>Discard</Button>
          <Button size="sm" disabled={saving} onClick={() => void review(change, true)}>Apply</Button>
        </div>
      </Collapsible>)}
    </TabsContent>
    <TabsContent value="Activity" className="mt-4 space-y-2">
      <div className="flex items-center justify-between"><h3 className="text-sm font-semibold">Recent events</h3><Button variant="ghost" size="xs" onClick={() => void refresh()}>Refresh</Button></div>
      {!audit.length && <EmptyPanel icon={HistoryIcon} title="No activity yet" description="Run a task to see grant exchanges and file events." />}
      <ItemGroup>
        {audit.map((entry, index) => <Item key={entry.time + index} size="sm">
          <ItemMedia variant="icon" className={
            entry.action === "Grant signed" ? "bg-destructive-muted text-destructive"
              : entry.action === "Token exchanged" || entry.action === "Change applied" ? "bg-success-muted text-success" : undefined
          }><HistoryIcon /></ItemMedia>
          <ItemContent className="min-w-0"><ItemTitle>{entry.action}</ItemTitle><ItemDescription className="break-all">{entry.detail}</ItemDescription></ItemContent>
          <time className="shrink-0 text-xs text-faint tabular-nums" dateTime={entry.time}>{new Date(entry.time).toLocaleTimeString()}</time>
        </Item>)}
      </ItemGroup>
    </TabsContent>
  </Tabs>;
}

// Uses the unified diff recipe from the design system's Diff documentation.
function ChangeDiff({ change }: { change: Change }) {
  return <div className="overflow-hidden rounded-lg ring-1 ring-border/70" style={{
    "--diffs-font-family": "var(--font-mono)",
    "--diffs-font-size": "12px",
    "--diffs-line-height": "20px",
  } as CSSProperties}>
    <MultiFileDiff oldFile={{ name: change.path, contents: change.before ?? "" }}
      newFile={{ name: change.path, contents: change.after }}
      options={{ diffStyle: "unified", theme: { light: "github-light", dark: "github-dark" }, themeType: "light",
        preferredHighlighter: "highlights", overflow: "scroll",
        unsafeCSS: ":host, :host * { --diffs-light-bg: var(--background) !important; --diffs-dark-bg: var(--background) !important; }" }} />
  </div>;
}

function EmptyPanel({ icon: Icon, title, description }: {
  icon: typeof FileIcon | typeof HistoryIcon; title: string; description: string;
}) {
  return <Empty className="bg-panel"><EmptyHeader><EmptyMedia variant="icon"><Icon /></EmptyMedia><EmptyTitle>{title}</EmptyTitle><EmptyDescription>{description}</EmptyDescription></EmptyHeader></Empty>;
}

function Settings({ help, snapshot, close, update }: {
  help: boolean; snapshot?: Snapshot; close: () => void; update: (value: Snapshot) => void;
}) {
  const [allowed, setAllowed] = useState(snapshot?.allowed ?? []);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function save() {
    setSaving(true);
    try {
      const response = await fetch("/api/session", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ allowed }) });
      if (!response.ok) throw new Error();
      update(await response.json());
      close();
    } catch { setError("Could not update permissions."); }
    finally { setSaving(false); }
  }

  return <Dialog open onOpenChange={open => { if (!open) close(); }}>
    <DialogContent>
      <DialogHeader>
        <DialogTitle>{help ? "About this workspace" : "Agent permissions"}</DialogTitle>
        <DialogDescription>{help ? "Inspect TypeScript files and review proposed edits in an isolated starter project." : "Choose the scopes the agent may request for its next tool call."}</DialogDescription>
      </DialogHeader>
      {help ? <Button variant="link" className="justify-start px-0" nativeButton={false} render={<a href="https://datatracker.ietf.org/doc/draft-carleton-workload-authz-grant/" target="_blank" rel="noreferrer" />}>Read the Workload Authorization Grant draft</Button> :
        <>
          <div className="grid gap-3">
            {scopes.map(scope => <Field orientation="horizontal" key={scope}>
              <FieldLabel htmlFor={scope}><code>{scope}</code></FieldLabel>
              <Switch id={scope} checked={allowed.includes(scope)} onCheckedChange={checked => setAllowed(current => checked ? [...current, scope] : current.filter(item => item !== scope))} />
            </Field>)}
          </div>
          {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
          <DialogFooter><Button variant="outline" onClick={close}>Cancel</Button><Button disabled={!snapshot || saving} onClick={() => void save()}>Save permissions</Button></DialogFooter>
        </>}
    </DialogContent>
  </Dialog>;
}
