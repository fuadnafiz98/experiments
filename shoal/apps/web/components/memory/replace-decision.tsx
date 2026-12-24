"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@workspace/ui/components/dialog";
import { PenIcon } from "@workspace/ui/components/icons";
import { Textarea } from "@workspace/ui/components/textarea";
import { replaceDecision } from "../../lib/api-actions";
import type { MemoryRecord } from "../../lib/contract";
import { InlineText } from "../rich-text";
import { errorText } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

/** Writes a newer decision into the conversation of an old one. Only decisions that still count have this button. */
export function ReplaceDecision({ record, onReplaced }: { record: MemoryRecord; onReplaced: () => void }) {
  const { channel } = useWorkspace();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  if (record.kind !== "decision" || record.status === "superseded" || record.revision === undefined || channel(record.channelId)?.archivedTs) return null;

  async function replace() {
    setBusy(true);
    setProblem(undefined);
    try {
      await replaceDecision(record.id, { text: text.trim(), revision: record.revision! });
      setOpen(false);
      setText("");
      onReplaced();
    } catch (reason) {
      setProblem(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button variant="ghost" size="icon-sm" aria-label={`Replace the decision: ${record.statement}`} title="Replace this decision" />}><PenIcon /></DialogTrigger>
      <DialogContent>
        <form className="flex flex-col gap-4" onSubmit={(event) => { event.preventDefault(); void replace(); }}>
          <DialogHeader>
            <DialogTitle>Replace this decision</DialogTitle>
            <DialogDescription><InlineText text={record.statement} /></DialogDescription>
          </DialogHeader>
          <Textarea aria-label="New decision" placeholder="What is decided now?" value={text} onChange={(event) => setText(event.target.value)} />
          <p className="text-xs text-muted-foreground">It is posted as your reply in the conversation of the old decision, which stays in the memory as replaced.</p>
          {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
          <DialogFooter><Button type="submit" disabled={busy || !text.trim()}>Post the new decision</Button></DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
