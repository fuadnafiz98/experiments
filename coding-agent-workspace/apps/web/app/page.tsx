"use client";

import { useChat } from "@ai-sdk/react";
import { DefaultChatTransport, type UIMessage } from "ai";
import {
  Activity, ArrowDown, ArrowRight, ArrowUp, BookOpen, Braces, Check, ChevronDown, ChevronRight,
  CircleHelp, CodeXml, FileCode2, FileText, FlaskConical, FolderClosed, GitBranch, GitPullRequest,
  KeyRound, Layers3, Menu, Plus, ScanLine, Shield, ShieldCheck, Square, Terminal, X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Audit, Identity } from "@coding-agent/workload";
import type { Change } from "@coding-agent/workspace";

type Snapshot = {
  identity: Identity; allowed: string[]; paths: string[]; changes: Change[];
  audit: Audit[]; mode: "demo" | "live"; model: string;
};
type Panel = "Identity" | "Files" | "Changes" | "Activity";
type Thread = { id: string; title: string; messages: UIMessage[] };
const starter: Thread = { id: "starter", title: "New session", messages: [] };
const actions = [
  { icon: BookOpen, label: "Explain the codebase", description: "Map out the project structure", prompt: "Explain the codebase and describe how the files fit together." },
  { icon: FlaskConical, label: "Write a test", description: "Add coverage to the starter kit", prompt: "Write a test that checks multiple names in the greeting function." },
  { icon: ScanLine, label: "Refactor a function", description: "Improve the greeting logic", prompt: "Refactor the greeting function to handle whitespace and empty names." },
];
const tabs = ["Identity", "Files", "Changes", "Activity"] as const;
const transport = new DefaultChatTransport({
  prepareSendMessagesRequest: ({ messages }) => ({
    body: {
      messages: messages.flatMap(({ id, role, parts }) => {
        const text = parts.filter(part => part.type === "text");
        return text.length ? [{ id, role, parts: text }] : [];
      }),
    },
  }),
});

function Brand() {
  return <span className="brand-mark"><Layers3 size={21} strokeWidth={2.2} /></span>;
}

export default function Home() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [panel, setPanel] = useState<Panel>("Identity");
  const [dialog, setDialog] = useState<"settings" | "help" | null>(null);
  const [mobile, setMobile] = useState(false);
  const [threads, setThreads] = useState<Thread[]>([starter]);
  const [selected, setSelected] = useState(starter.id);
  const [notice, setNotice] = useState("");
  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/session", { cache: "no-store" });
      if (!response.ok) throw new Error();
      const next = await response.json() as Snapshot;
      setSnapshot(next);
      setNotice("");
    } catch { setNotice("Could not load the workspace. Try refreshing the page."); }
  }, []);
  useEffect(() => { void refresh(); }, [refresh]);
  const remember = useCallback((id: string, messages: UIMessage[]) => {
    const first = messages.find(message => message.role === "user")?.parts.find(part => part.type === "text");
    setThreads(current => current.map(thread => thread.id === id ? { ...thread, title: first?.text ?? "New session", messages } : thread));
  }, []);
  const thread = threads.find(item => item.id === selected) ?? starter;
  const [running, setRunning] = useState(false);

  function newSession() {
    if (running) return;
    const next = { id: crypto.randomUUID(), title: "New session", messages: [] };
    setThreads(current => [next, ...current.filter(item => item.messages.length)]);
    setSelected(next.id);
    setMobile(false);
  }

  return <div className="shell">
    {mobile && <button className="scrim" aria-label="Close menu" onClick={() => setMobile(false)} />}
    <aside className={`sidebar ${mobile ? "shown" : ""}`}>
      <div className="brand"><Brand /><b>Coding Agent Workspace</b></div>
      <div className="workspace-picker"><div className="workspace-icon"><Terminal size={17} /></div><div><strong>Starter Kit</strong><small>TypeScript workspace</small></div></div>
      <button className="new-session" disabled={running} onClick={newSession}><Plus size={17} /> New session</button>
      <div className="nav-label">WORKSPACE</div>
      <div className="navigation">
        <button className={panel === "Identity" ? "selected" : ""} onClick={() => { setPanel("Identity"); setMobile(false); }}><Terminal size={17} /> Agent workspace</button>
        <button className={panel === "Files" ? "selected" : ""} onClick={() => { setPanel("Files"); setMobile(false); }}><FolderClosed size={17} /> Workspace files</button>
        <button className={panel === "Activity" ? "selected" : ""} onClick={() => { setPanel("Activity"); setMobile(false); }}><Activity size={17} /> Activity log</button>
      </div>
      <div className="nav-label sessions-label">SESSIONS</div>
      <div className="thread-list">{threads.map(item => <button key={item.id} disabled={running && item.id !== selected} className={selected === item.id ? "current-thread" : ""} onClick={() => { setSelected(item.id); setMobile(false); }}><span className="thread-dot" /><span>{item.title}</span></button>)}</div>
      <div className="sidebar-bottom">
        <button onClick={() => setDialog("help")}><CircleHelp size={17} /> About this workspace</button>
        <div className="profile"><span className="avatar">W</span><div><strong>Workspace owner</strong><small>Local workspace</small></div></div>
      </div>
    </aside>
    <div className="workbench">
      <header className="topbar">
        <div className="breadcrumbs"><button className="icon-btn mobile-menu" aria-label="Open menu" onClick={() => setMobile(true)}><Menu size={19} /></button><Terminal size={17} /><span>Workspace</span><ChevronRight size={14} /><strong>Agent</strong></div>
        <div className="top-actions"><span className="branch"><GitBranch size={15} /> main</span><button className="outline" onClick={() => setDialog("settings")}><ShieldCheck size={16}/> <span>Permissions</span></button></div>
      </header>
      <div className="content-grid">
        <Conversation key={thread.id} thread={thread} ready={!!snapshot} mode={snapshot?.mode} model={snapshot?.model}
          remember={remember} refresh={refresh} setRunning={setRunning} onReview={() => setPanel("Changes")} />
        <Inspector panel={panel} setPanel={setPanel} snapshot={snapshot} onSettings={() => setDialog("settings")} refresh={refresh} update={setSnapshot} />
      </div>
    </div>
    {notice && <div className="toast" role="alert">{notice}</div>}
    {dialog && <Settings help={dialog === "help"} snapshot={snapshot} close={() => setDialog(null)} update={setSnapshot} />}
  </div>;
}

function Conversation({ thread, ready, mode, model, remember, refresh, setRunning, onReview }: {
  thread: Thread; ready: boolean; mode?: Snapshot["mode"]; model?: string; remember: (id: string, messages: UIMessage[]) => void;
  refresh: () => Promise<void>; setRunning: (value: boolean) => void; onReview: () => void;
}) {
  const [input, setInput] = useState("");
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
    void sendMessage({ text: text.trim() });
  }

  return <main className="conversation">
    <div className="conversation-scroll">
      {!messages.length ? <div className="welcome">
        <div className="hero">
          <div className="hero-art" aria-hidden="true"><div className="orbit o1"/><div className="orbit o2"/><div className="orbit o3"/><div className="core"><CodeXml size={47} strokeWidth={1.35}/></div><i className="node n1"/><i className="node n2"/><i className="node n3"/></div>
          <div className="hero-copy"><h1>Coding Agent Workspace</h1><p>Explore project files, write tests, and review proposed edits.</p></div>
        </div>
        <div className="start-heading"><h2>Start a task</h2><p>Choose a starting point or describe what you want to build.</p></div>
        <div className="suggestions">{actions.map(({ icon: Icon, label, description, prompt }) => <button disabled={!ready} key={label} onClick={() => submit(prompt)}><span className="suggestion-icon"><Icon size={18}/></span><ArrowRight className="card-arrow" size={16}/><strong>{label}</strong><small>{description}</small></button>)}</div>
      </div> : <div className="transcript">
        {messages.map(message => <article key={message.id} className={`message ${message.role}`}>
          <div className="message-author">{message.role === "assistant" ? <><Brand/> Coding Agent</> : <><span className="avatar">W</span> You</>}</div>
          {message.parts.map((part, index) => {
            if (part.type === "text") return <p key={index}>{part.text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((text, i) => text.startsWith("**") && text.endsWith("**") ? <b key={i}>{text.slice(2, -2)}</b> : text.startsWith("`") && text.endsWith("`") ? <code key={i}>{text.slice(1, -1)}</code> : text)}</p>;
            if (part.type === "tool-proposeChange") return <button key={index} className="outline" onClick={onReview}><GitPullRequest size={15}/> Review changes</button>;
            if (part.type.startsWith("tool-")) return <div key={index} className="tool-part"><Terminal size={14}/> {part.type.slice(5).replace(/([a-z])([A-Z])/g, "$1 $2")}</div>;
            return null;
          })}
        </article>)}
        {busy && <div className="thinking"><span/> Agent is working…</div>}
        {error && <div className="inline-error" role="alert">{error.message}</div>}
        <div ref={end}/>
      </div>}
    </div>
    <div className="composer-wrap">
      <form className="composer" onSubmit={event => { event.preventDefault(); submit(input); }}>
        <textarea aria-label="Message the coding agent" placeholder="Describe a coding task…" value={input} maxLength={10000} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); submit(input); } }} />
        <div className="composer-controls"><span className="model"><Braces size={15}/> {mode === "live" ? model?.split("/").at(-1) : "Demo model"}</span><div><span className="enter-hint">Enter to send</span>{busy ? <button className="send" type="button" aria-label="Stop run" onClick={() => { void stop(); void refresh(); }}><Square size={15}/></button> : <button className="send" type="submit" disabled={!input.trim() || !ready} aria-label="Send message"><ArrowUp size={19}/></button>}</div></div>
      </form>
      <div className="composer-note"><ShieldCheck size={13}/> File changes require your approval.</div>
    </div>
  </main>;
}

function Inspector({ panel, setPanel, snapshot, onSettings, refresh, update }: {
  panel: Panel; setPanel: (value: Panel) => void; snapshot?: Snapshot; onSettings: () => void;
  refresh: () => Promise<void>; update: (value: Snapshot) => void;
}) {
  const [file, setFile] = useState("");
  const [source, setSource] = useState("");
  const [fileStatus, setFileStatus] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [saving, setSaving] = useState("");
  const [expanded, setExpanded] = useState<string>();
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
    setSaving(change.id);
    setReviewError("");
    try {
      const response = await fetch("/api/changes", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: change.id, apply }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      update(data);
    } catch (error) {
      await refresh();
      setReviewError(error instanceof Error ? error.message : "Could not review the change.");
    } finally { setSaving(""); }
  }

  return <aside className="inspector">
    <div className="inspector-title"><ShieldCheck size={18}/><h2>Agent control</h2></div>
    <div className="tabs" aria-label="Agent control">{tabs.map(tab => <button key={tab} className={panel === tab ? "active" : ""} aria-pressed={panel === tab} onClick={() => setPanel(tab)}>{tab}{tab === "Changes" && pending.length > 0 && <span>{pending.length}</span>}</button>)}</div>
    <div className="inspector-body">
      {panel === "Identity" && <>
        <div className="section-title"><h3>Workload identity</h3><span className={`status ${allowed.length ? "" : "off"}`}><i/>{snapshot ? allowed.length ? "Active" : "Revoked" : "Loading"}</span></div>
        <div className="identity-card"><span className="agent-icon"><Terminal size={20}/></span><div><strong>Coding Agent</strong><small>Coding workload</small></div></div>
        <dl className="identity-details"><div><dt>Subject</dt><dd title={snapshot?.identity.id}>{snapshot ? snapshot.identity.id.slice(0, 8) + "…" : "—"}</dd></div><div><dt>Grant type</dt><dd>JWT bearer</dd></div><div><dt>Grant lifetime</dt><dd>60 seconds</dd></div></dl>
        <div className="inspector-section"><div className="section-title"><h3>Permission scopes</h3><button className="text-button" onClick={onSettings}>Manage</button></div><div className="scopes">{["workspace:read", "workspace:write"].map(scope => <div key={scope}><KeyRound size={15}/><code>{scope}</code>{allowed.includes(scope) ? <Check className="allowed" size={15}/> : <X size={15}/>}</div>)}</div></div>
        <div className="trust-card"><Shield size={17}/><div><strong>Workload Authorization Grant</strong><p>The agent exchanges a signed grant for a short-lived access token scoped to this workspace.</p></div></div>
      </>}
      {panel === "Files" && <>
        <div className="section-title"><h3>Workspace files</h3><span className="small-muted">{snapshot?.paths.length ?? 0} files</span></div>
        <div className="file-list">{snapshot?.paths.map(path => <button key={path} className={file === path ? "chosen" : ""} onClick={() => { setFileStatus("Loading file…"); setSource(""); setFile(path); }} disabled={file === path}><FileCode2 size={16}/><code>{path}</code><ChevronRight size={14}/></button>)}</div>
        {file && <div className="file-preview"><h4>{file}</h4>{fileStatus ? <p>{fileStatus}</p> : <pre>{source}</pre>}</div>}
      </>}
      {panel === "Changes" && <>
        <div className="section-title"><h3>Pending changes</h3><span className="small-muted">{pending.length} pending</span></div>
        {reviewError && <p className="inline-error" role="alert">{reviewError}</p>}
        {!pending.length && <div className="empty-panel"><GitPullRequest size={25}/><strong>No changes to review</strong><p>Proposed edits will appear here for approval.</p></div>}
        {pending.map(change => <div className="change" key={change.id}><button className="change-title" onClick={() => setExpanded(expanded === change.id ? undefined : change.id)}><FileText size={16}/><code>{change.path}</code><ChevronDown size={15}/></button>{expanded === change.id && <div className="diff">{change.before !== null && <pre className="removed">{change.before}</pre>}<pre className="added">{change.after}</pre></div>}<div className="review-actions"><button disabled={!!saving} className="outline" onClick={() => void review(change, false)}>Discard</button><button disabled={!!saving} className="primary" onClick={() => void review(change, true)}>Apply</button></div></div>)}
      </>}
      {panel === "Activity" && <>
        <div className="section-title"><h3>Activity log</h3><button className="text-button" onClick={() => void refresh()}>Refresh</button></div>
        {!audit.length && <div className="empty-panel"><Activity size={25}/><strong>No activity yet</strong><p>Run a task to see grant exchanges and file events.</p></div>}
        <div className="activity-list">{audit.map((entry, index) => <div key={entry.time + index}><span className="activity-icon"><Activity size={14}/></span><div><strong>{entry.action}</strong><p>{entry.detail}</p><time dateTime={entry.time}>{new Date(entry.time).toLocaleTimeString()}</time></div></div>)}</div>
      </>}
    </div>
    <footer className="inspector-footer"><span><i/> {snapshot?.mode === "live" ? "AI Gateway connected" : "Local sandbox"}</span><button className="icon-btn" title="Latest activity" aria-label="Latest activity" onClick={() => setPanel("Activity")}><ArrowDown size={15}/></button></footer>
  </aside>;
}

function Settings({ help, snapshot, close, update }: { help: boolean; snapshot?: Snapshot; close: () => void; update: (value: Snapshot) => void }) {
  const [allowed, setAllowed] = useState(snapshot?.allowed ?? []);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { dialog.current?.showModal(); }, []);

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

  return <dialog ref={dialog} onCancel={close} className="dialog">
    <div className="dialog-title"><h2>{help ? "About this workspace" : "Agent permissions"}</h2><button className="icon-btn" aria-label="Close" onClick={close}><X size={20}/></button></div>
    {help ? <><p>This is a coding workspace for inspecting TypeScript files and proposing edits. The starter repository is isolated to your browser session.</p><p>Choose a task to see authorization and file events in Activity. Review proposed edits in Changes.</p><a href="https://datatracker.ietf.org/doc/draft-carleton-workload-authz-grant/" target="_blank" rel="noreferrer">Read the Workload Authorization Grant draft</a></> : <>
      <p>Choose the scopes the agent may request. Changes apply immediately to agent tool calls.</p>
      {["workspace:read", "workspace:write"].map(scope => <label className="permission" key={scope}><input type="checkbox" checked={allowed.includes(scope)} onChange={event => setAllowed(current => event.target.checked ? [...current, scope] : current.filter(item => item !== scope))}/><code>{scope}</code></label>)}
      {error && <p className="inline-error" role="alert">{error}</p>}
      <div className="dialog-actions"><button className="outline" onClick={close}>Cancel</button><button className="primary" disabled={!snapshot || saving} onClick={() => void save()}>Save permissions</button></div>
    </>}
  </dialog>;
}
