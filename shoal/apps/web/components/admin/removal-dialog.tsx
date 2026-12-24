"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@workspace/ui/components/alert-dialog";
import { Spinner } from "@workspace/ui/components/spinner";
import { applyRemoval, previewRemoval, type RemovalRequest } from "../../lib/api-actions";
import type { RemovalPreview } from "../../lib/contract";
import { formatNumber, plural } from "../format";
import { errorText } from "../use-resource";

/** Counts what would go before anybody can confirm it. The server refuses if the number has changed by then. */
export function RemovalDialog({ rule, title, note, onClose, onRemoved }: { rule: RemovalRequest; title: string; note: string; onClose: () => void; onRemoved: (messages: number) => void }) {
  const [preview, setPreview] = useState<RemovalPreview>();
  const [problem, setProblem] = useState<string>();
  const [removing, setRemoving] = useState(false);
  const asked = useRef(rule);

  useEffect(() => {
    let left = false;
    previewRemoval(asked.current).then((found) => { if (!left) setPreview(found); }, (reason: unknown) => { if (!left) setProblem(errorText(reason)); });
    return () => { left = true; };
  }, []);

  async function remove() {
    setRemoving(true);
    setProblem(undefined);
    try {
      const { messages } = await applyRemoval(asked.current, preview!.messages);
      onRemoved(messages);
      onClose();
    } catch (reason) {
      setProblem(errorText(reason));
      setPreview(await previewRemoval(asked.current).catch(() => undefined));
      setRemoving(false);
    }
  }

  // Own messages can be in a channel that the person has no access to any more, for example after a thread was moved.
  const outOfSight = preview && rule.kind === "person" ? preview.messages - preview.channels.reduce((sum, { messages }) => sum + messages, 0) : 0;
  const isNothing = preview && !preview.messages && !preview.documents && rule.kind !== "channel";
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open && !removing) onClose(); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{note} This cannot be undone.</AlertDialogDescription>
        </AlertDialogHeader>
        <div className="flex flex-col gap-2 text-sm" aria-live="polite">
          {!preview && !problem && <p className="flex items-center gap-2 text-muted-foreground"><Spinner />Counting. Nothing is deleted yet.</p>}
          {preview && (
            <>
              <p className="text-title">{isNothing ? "Nothing would be deleted." : `This deletes ${plural(preview.messages, "message")}, ${plural(preview.threads, "thread")}, ${plural(preview.records, "record")} of the memory and ${plural(preview.documents, "document")}.`}</p>
              {preview.elsewhere && <p className="text-muted-foreground">If there are messages in private channels or direct messages that you cannot read, they stay. The person can delete those from the menu with their own name.</p>}
              {outOfSight > 0 && <p className="text-muted-foreground">{plural(outOfSight, "message")} of these {outOfSight === 1 ? "is" : "are"} in channels that you cannot read any more.</p>}
              {preview.channels.length > 1 && <p className="text-muted-foreground">{preview.channels.slice(0, 5).map(({ name, messages }) => `${name}: ${formatNumber(messages)}`).join(", ")}{preview.channels.length > 5 ? `, and ${plural(preview.channels.length - 5, "more channel")}` : ""}</p>}
              <p className="text-xs text-muted-foreground">Reef finds {plural(preview.indexed, "message")} with the same conditions{outOfSight > 0 && " in the channels that you can read"}{preview.indexed === preview.messages - outOfSight ? "." : ". The numbers can differ while messages are being indexed, or when a channel is archived."}</p>
            </>
          )}
          {problem && <p role="alert" className="text-destructive">{problem}</p>}
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={removing}>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" disabled={!preview || isNothing || removing} onClick={() => void remove()}>{preview ? `Delete ${plural(preview.messages, "message")}` : "Delete"}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
