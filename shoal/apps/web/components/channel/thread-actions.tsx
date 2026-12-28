"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@workspace/ui/components/dialog";
import { Field, FieldLabel } from "@workspace/ui/components/field";
import { BotIcon, CheckIcon, RefreshIcon, ShareIcon } from "@workspace/ui/components/icons";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { changeThread, draftFromThread } from "../../lib/api-actions";
import type { Id, Thread } from "../../lib/contract";
import { plural } from "../format";
import { errorText } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

export function ThreadActions({ thread, onChanged, onMoved }: { thread: Thread; onChanged: () => void; onMoved: (channelId: Id) => void }) {
  const { session, channel } = useWorkspace();
  const [busy, setBusy] = useState(false);
  const [moving, setMoving] = useState(false);
  const [note, setNote] = useState<{ text: string; failed: boolean }>();
  const open = thread.status === "open";
  const mayMove = channel(thread.channelId)?.kind === "public" && (session?.isAdministrator || session?.viewer.id === thread.root.authorId);

  async function run(work: () => Promise<string | void>) {
    setBusy(true);
    setNote(undefined);
    try {
      const text = await work();
      if (text) setNote({ text, failed: false });
    } catch (reason) {
      setNote({ text: errorText(reason), failed: true });
    } finally {
      setBusy(false);
    }
  }

  const draft = () => run(async () => {
    const { drafted } = await draftFromThread(thread.id);
    return drafted ? `The agent proposed ${plural(drafted, "record")}. Accept or discard them on the Memory page.` : "The agent found nothing new to remember here.";
  });

  return (
    <div className="flex w-full flex-col gap-2">
      <div className="flex flex-wrap gap-2">
        <Button size="xs" variant="outline" disabled={busy} onClick={() => void run(async () => { await changeThread(thread.id, { status: open ? "resolved" : "open" }); onChanged(); })}>
          {open ? <CheckIcon /> : <RefreshIcon />}{open ? "Mark resolved" : "Open again"}
        </Button>
        <Button size="xs" variant="outline" disabled={busy} onClick={() => void draft()}><BotIcon />Propose records</Button>
        {mayMove && <Button size="xs" variant="outline" disabled={busy} onClick={() => setMoving(true)}><ShareIcon />Move</Button>}
      </div>
      {note && <p role={note.failed ? "alert" : "status"} className={`text-xs ${note.failed ? "text-destructive" : "text-muted-foreground"}`}>{note.text}</p>}
      <MoveDialog thread={thread} open={moving} onOpenChange={setMoving} onMoved={onMoved} />
    </div>
  );
}

function MoveDialog({ thread, open, onOpenChange, onMoved }: { thread: Thread; open: boolean; onOpenChange: (open: boolean) => void; onMoved: (channelId: Id) => void }) {
  const { session } = useWorkspace();
  const [target, setTarget] = useState("");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const channels = (session?.channels ?? []).filter(({ id, kind, archivedTs }) => id !== thread.channelId && kind !== "dm" && !archivedTs);
  const isPrivate = channels.find(({ id }) => id === target)?.kind === "private";

  async function move() {
    setBusy(true);
    setProblem(undefined);
    try {
      await changeThread(thread.id, { channelId: target });
      onOpenChange(false);
      onMoved(target);
    } catch (reason) {
      setProblem(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Move this thread</DialogTitle>
          <DialogDescription>The first message and all replies go to the other channel. Links to them keep working.</DialogDescription>
        </DialogHeader>
        <Field>
          <FieldLabel htmlFor="move-target">Channel</FieldLabel>
          <NativeSelect id="move-target" className="w-full" value={target} onChange={(event) => setTarget(event.target.value)}>
            <NativeSelectOption value="">Choose a channel</NativeSelectOption>
            {channels.map(({ id, name, kind }) => <NativeSelectOption key={id} value={id}>{kind === "public" ? `#${name}` : `${name} (private)`}</NativeSelectOption>)}
          </NativeSelect>
        </Field>
        {isPrivate && <p className="text-sm text-muted-foreground">Only members of this private channel can read the thread afterwards, and it cannot be moved back.{!session?.isAdministrator && " Everybody who wrote in it has to be a member."}</p>}
        {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
        <DialogFooter><Button disabled={!target || busy} onClick={() => void move()}>Move thread</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
