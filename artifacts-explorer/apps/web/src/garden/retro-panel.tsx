import { useMemo, useState } from "react";
import { useAgentContextTray, useCodeSelection, useFile, useFilePaths, useRefs } from "@cloudflare/artifacts/react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { XIcon } from "@workspace/ui/components/icons";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Spinner } from "@workspace/ui/components/spinner";
import { Textarea } from "@workspace/ui/components/textarea";
import { toast } from "@workspace/ui/components/toast";
import { cn } from "@workspace/ui/lib/utils";
import { postAction, shortHash, useLive, type Workspace } from "./garden-data";
import { Section, TextBlock } from "./memory-views";

const PROMPT_HEADER =
  "You are the next agent working in this memory repository. A reviewer flagged the lines below. Read each note, fix or remove the memory it points at, and do not repeat the mistake.";

/**
 * Retro: select lines in a memory file with useCodeSelection, attach them to
 * useAgentContextTray with a note, preview the prompt the next agent would
 * get, and commit it as a correction.
 */
export function RetroPanel({ workspace, canWrite }: { workspace: Workspace; canWrite: boolean }) {
  const { afterWrite } = useLive();
  const refs = useRefs({ namespace: workspace.namespace, repo: workspace.repo });
  const [ref, setRef] = useState("main");
  const [path, setPath] = useState<string>("");
  const paths = useFilePaths({ namespace: workspace.namespace, repo: workspace.repo, ref });
  const memoryPaths = useMemo(() => (paths.data ?? []).filter((item) => item.endsWith(".md") && !item.startsWith("sessions/")).sort(), [paths.data]);
  const activePath = path && memoryPaths.includes(path) ? path : (memoryPaths.find((item) => item.startsWith("lessons/")) ?? memoryPaths[0] ?? "");
  const revision = refs.data?.branches.find((branch) => branch.name === ref)?.hash;
  const file = useFile({ namespace: workspace.namespace, repo: workspace.repo, ref, path: activePath || undefined, maxBytes: 4 * 1024 * 1024 });
  const contents = file.data?.file.contents;
  const selection = useCodeSelection({ namespace: workspace.namespace, repo: workspace.repo, revision, path: activePath, contents });
  const tray = useAgentContextTray();
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [anchor, setAnchor] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);

  function pickLine(line: number, extend: boolean) {
    if (extend && anchor !== null) {
      selection.setRange({ start: Math.min(anchor, line), end: Math.max(anchor, line) });
    } else {
      setAnchor(line);
      selection.setRange({ start: line, end: line });
    }
  }

  function attach() {
    if (!selection.selection || !note.trim()) return;
    tray.add(selection.selection);
    setNotes((current) => ({ ...current, [selection.selection!.citation]: note.trim() }));
    setNote("");
    selection.clear();
    setAnchor(null);
  }

  const prompt = useMemo(() => {
    if (!tray.items.length) return "";
    const noteLines = tray.items.map((item, index) => `${index + 1}. ${item.citation}: ${notes[item.citation] ?? "(no note)"}`);
    return [PROMPT_HEADER, "", "Reviewer notes:", ...noteLines, "", tray.toPromptBlock()].join("\n");
  }, [tray, notes]);

  async function commit() {
    setBusy(true);
    try {
      const note = tray.items.map((item) => `- ${item.citation}: ${notes[item.citation] ?? ""}`).join("\n");
      const result = await postAction<{ path: string }>(workspace, "correction", {
        note,
        prompt,
        citations: tray.items.map((item) => ({ path: item.path, citation: item.citation })),
      });
      afterWrite(workspace);
      tray.clear();
      setNotes({});
      toast.add({ title: "Correction committed", description: `Wrote ${result.path} and linked it from the cited files.` });
    } catch (error) {
      toast.add({ title: "Correction failed", description: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  const lines = contents?.split("\n") ?? [];
  const range = selection.range;
  const branches = refs.data?.branches ?? [];

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <Section
        title="Select lines"
        description="Click a line, then shift-click another to select a range. Add a note that says what is wrong."
        actions={
          <>
            <NativeSelect size="sm" aria-label="Branch" value={ref} onChange={(event) => setRef(event.target.value)}>
              {(branches.length ? branches.map((branch) => branch.name) : ["main"]).map((name) => (
                <NativeSelectOption key={name} value={name}>
                  {name}
                </NativeSelectOption>
              ))}
            </NativeSelect>
            <NativeSelect size="sm" aria-label="Memory file" value={activePath} onChange={(event) => setPath(event.target.value)}>
              {memoryPaths.map((item) => (
                <NativeSelectOption key={item} value={item}>
                  {item}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </>
        }
      >
        {file.isLoading || !contents ? (
          <Spinner />
        ) : (
          <div className="overflow-x-auto rounded-lg bg-background py-1.5 font-mono text-xs leading-5" role="listbox" aria-label="File lines" data-retro-file={activePath}>
            {lines.map((text, index) => {
              const line = index + 1;
              const selected = range !== null && line >= range.start && line <= range.end;
              return (
                <button
                  key={line}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  data-line={line}
                  onClick={(event) => pickLine(line, event.shiftKey)}
                  className={cn("flex w-full cursor-pointer gap-3 px-3 text-left whitespace-pre hover:bg-muted", selected && "bg-warning-muted")}
                >
                  <span className="w-6 shrink-0 text-right text-faint select-none">{line}</span>
                  <span>{text || " "}</span>
                </button>
              );
            })}
          </div>
        )}
        <div className="flex flex-col gap-2">
          <p className="text-xs text-muted-foreground" data-selection>
            {selection.selection ? `Selected ${selection.selection.citation}` : "No lines selected."}
          </p>
          <Textarea aria-label="Note" placeholder="This lesson is wrong because…" value={note} onChange={(event) => setNote(event.target.value)} rows={2} />
          <div>
            <Button size="sm" onClick={attach} disabled={!selection.selection || !note.trim()}>
              Add to agent context
            </Button>
          </div>
        </div>
      </Section>

      <Section
        title="Agent context"
        description="useAgentContextTray keeps the selections; this is the prompt the next agent would receive."
        actions={
          <Button size="sm" onClick={commit} disabled={!canWrite || !tray.items.length || busy}>
            {busy ? <Spinner /> : null}
            Commit as correction
          </Button>
        }
      >
        {tray.items.length === 0 ? (
          <p className="text-xs text-muted-foreground">Nothing attached yet.</p>
        ) : (
          <ul className="flex flex-col gap-1.5" aria-label="Attached selections">
            {tray.items.map((item) => (
              <li key={item.citation} className="flex items-start gap-2 rounded-lg bg-background px-3 py-2 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono">{item.path}</span>
                    <Badge variant="outline">
                      L{item.startLine}
                      {item.endLine !== item.startLine ? `–${item.endLine}` : ""} @ {shortHash(item.revision)}
                    </Badge>
                  </div>
                  <p className="mt-1 text-muted-foreground">{notes[item.citation]}</p>
                </div>
                <Button size="icon-xs" variant="ghost" aria-label={`Remove ${item.citation}`} onClick={() => tray.remove(item)}>
                  <XIcon />
                </Button>
              </li>
            ))}
          </ul>
        )}
        {prompt && <TextBlock label="Prompt for the next agent" text={prompt} />}
        {!canWrite && <p className="text-xs text-muted-foreground">You can read this workspace but not commit corrections.</p>}
      </Section>
    </div>
  );
}
