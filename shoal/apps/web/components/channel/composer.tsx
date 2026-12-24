"use client";

import { useState } from "react";
import { ArrowUpIcon } from "@workspace/ui/components/icons";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupTextarea } from "@workspace/ui/components/input-group";
import { Spinner } from "@workspace/ui/components/spinner";
import { postMessage } from "../../lib/api";
import type { Id, Message, ReefCall } from "../../lib/contract";
import { formatMs } from "../format";
import { errorText } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

type Outcome = { kind: "indexed"; text: string } | { kind: "failed"; text: string } | null;

function describeIndexing(message: Message, calls: ReefCall[]): string {
  if (message.state?.indexing) return "Saved, indexing. Everybody can read it, and search finds it in a moment.";
  const writes = calls.filter((call) => call.operation === "write");
  if (!writes.length) return "Posted. Reef has not indexed this message yet.";
  const total = writes.reduce((sum, call) => sum + call.clientMs, 0);
  return `Posted and indexed in ${writes.map((call) => call.namespace).join(", ")} in ${formatMs(total)}`;
}

export function Composer({ channelId, threadId, label, onPosted }: { channelId: Id; threadId?: Id; label: string; onPosted: (message: Message) => void }) {
  const { session } = useWorkspace();
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const viewer = session?.viewer;
  const ready = Boolean(viewer && text.trim() && !sending);

  async function submit() {
    if (!viewer || !ready) return;
    setSending(true);
    setOutcome(null);
    try {
      const { message, reef } = await postMessage(channelId, { text: text.trim(), threadId });
      setText("");
      setOutcome({ kind: "indexed", text: describeIndexing(message, reef) });
      onPosted(message);
    } catch (reason) {
      setOutcome({ kind: "failed", text: `Message not sent. ${errorText(reason)}` });
    } finally {
      setSending(false);
    }
  }

  return (
    <form className="shrink-0 px-3 pb-2 sm:px-4" onSubmit={(event) => { event.preventDefault(); void submit(); }}>
      <InputGroup className="min-h-10 items-end">
        <InputGroupTextarea
          aria-label={label}
          placeholder={label}
          rows={1}
          className="max-h-40 min-h-9 min-w-0 overflow-y-auto"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
            event.preventDefault();
            void submit();
          }}
        />
        <InputGroupAddon align="inline-end" className="py-1">
          <InputGroupButton type="submit" size="icon-sm" variant="default" disabled={!ready} aria-label="Send message">{sending ? <Spinner /> : <ArrowUpIcon />}</InputGroupButton>
        </InputGroupAddon>
      </InputGroup>
      <p role="status" className={`mt-1 h-4 truncate text-xs ${outcome?.kind === "failed" ? "text-destructive" : "text-muted-foreground"}`}>
        {sending ? "Posting and indexing" : outcome?.text ?? (viewer ? `Posting as ${viewer.name}` : "")}
      </p>
    </form>
  );
}
