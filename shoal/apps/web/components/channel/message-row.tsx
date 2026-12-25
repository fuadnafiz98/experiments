"use client";

import { useEffect, useState } from "react";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Bubble, BubbleContent } from "@workspace/ui/components/bubble";
import { Button } from "@workspace/ui/components/button";
import { BookmarkIcon, TriangleAlertIcon } from "@workspace/ui/components/icons";
import { Message as MessageLayout, MessageAvatar, MessageContent, MessageFooter, MessageHeader } from "@workspace/ui/components/message";
import { Textarea } from "@workspace/ui/components/textarea";
import { StatusError } from "../../lib/api";
import { editMessage, getMessage } from "../../lib/api-actions";
import type { Id, Message, Person } from "../../lib/contract";
import { formatDateTime, formatTime, plural } from "../format";
import { KindBadge } from "../kind-badge";
import { PersonAvatar } from "../person-avatar";
import { RichText } from "../rich-text";
import { errorText } from "../use-resource";
import { DocumentAttachment } from "./document-attachment";
import { MessageActions, Reactions } from "./message-actions";

export interface MessageHandlers {
  /** Without these, as in an archived channel, a message can only be read. */
  onChanged?: (message: Message) => void;
  onRemoved?: (id: Id) => void;
}

const INDEXING_CHECK_MS = 2_000;

export function MessageRow({ message, author, highlighted, onOpenThread, onOpenDocument, onChanged, onRemoved }: MessageHandlers & {
  message: Message; author: Person | undefined; highlighted: boolean;
  onOpenThread?: (id: Id) => void; onOpenDocument: (id: Id) => void;
}) {
  const { kind, documentId, replyCount, state } = message;
  const [editing, setEditing] = useState(false);
  const [problem, setProblem] = useState<string>();
  const changeable = Boolean(state && !state.removed && onChanged && onRemoved);
  useIndexing(message, onChanged);

  return (
    <article
      aria-label={`${author?.name ?? "Unknown person"}, ${formatDateTime(message.ts)}`}
      aria-current={highlighted || undefined}
      className="group/row rounded-lg px-3 py-2 aria-[current=true]:bg-accent"
    >
      <MessageLayout className="gap-3">
        <MessageAvatar className="self-start group-has-data-[slot=message-footer]/message:translate-y-0"><PersonAvatar person={author} /></MessageAvatar>
        <MessageContent className="gap-1">
          <MessageHeader className="h-5 gap-2">
            <span className="truncate text-sm font-semibold text-title">{author?.name ?? "Unknown person"}</span>
            <time dateTime={message.ts} title={formatDateTime(message.ts)} className="shrink-0 tabular-nums">{formatTime(message.ts)}</time>
            {kind !== "message" && <KindBadge kind={kind} />}
            {state?.editedTs && !state.removed && <span className="shrink-0" title={`Edited ${formatDateTime(state.editedTs)}`}>edited</span>}
            {state?.pinned && <Badge variant="outline"><BookmarkIcon />Pinned</Badge>}
            {state?.indexing && <span role="status" className="shrink-0" title="Everybody can read it here already. Search finds it in a moment.">Saved, indexing</span>}
            {changeable && !editing && (
              <span className="ml-auto opacity-0 group-focus-within/row:opacity-100 group-hover/row:opacity-100 has-data-popup-open:opacity-100 pointer-coarse:opacity-100">
                <MessageActions message={message} author={author} onEdit={() => { setProblem(undefined); setEditing(true); }} onChanged={onChanged!} onRemoved={onRemoved!} onProblem={setProblem} />
              </span>
            )}
          </MessageHeader>
          <Bubble variant="ghost" className={editing ? "w-full" : undefined}>
            <BubbleContent className={editing ? "w-full" : undefined}>
              {editing && state ? <MessageEditor message={message} onDone={(edited) => { setEditing(false); if (edited) onChanged?.(edited); }} />
                : state?.removed ? <span className="text-muted-foreground italic">{message.text}</span> : <RichText text={message.text} />}
            </BubbleContent>
          </Bubble>
          {documentId && <DocumentAttachment documentId={documentId} onOpen={onOpenDocument} />}
          {state && state.reactions.length > 0 && <Reactions message={message} onChanged={changeable ? onChanged : undefined} onProblem={setProblem} />}
          {problem && <p role="alert" className="text-xs text-destructive">{problem}</p>}
          {onOpenThread && (
            <MessageFooter><Button variant="link" size="xs" className="px-0 text-muted-foreground" onClick={() => onOpenThread(message.id)}>{replyCount > 0 ? plural(replyCount, "reply", "replies") : "Reply"}</Button></MessageFooter>
          )}
        </MessageContent>
      </MessageLayout>
    </article>
  );
}

/** Asks again until Reef has the message. */
function useIndexing({ id, state }: Message, onChanged: MessageHandlers["onChanged"]) {
  const indexing = state?.indexing ?? false;
  useEffect(() => {
    if (!indexing || !onChanged) return;
    const timer = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      getMessage(id).then(({ message }) => { if (!message.state?.indexing) onChanged(message); }, () => undefined);
    }, INDEXING_CHECK_MS);
    return () => clearInterval(timer);
  }, [id, indexing, onChanged]);
}

function MessageEditor({ message, onDone }: { message: Message; onDone: (edited: Message | null) => void }) {
  const [text, setText] = useState(message.text);
  /** The version that the text starts from. Saving succeeds only if nobody changed it since. */
  const [base, setBase] = useState(message);
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<string>();
  const [newer, setNewer] = useState<Message>();

  async function save() {
    if (!text.trim() || saving) return;
    setSaving(true);
    setProblem(undefined);
    try {
      onDone((await editMessage(message.id, { text: text.trim(), version: base.state!.version })).message);
    } catch (reason) {
      const current = reason instanceof StatusError && reason.status === 409 ? await getMessage(message.id).catch(() => null) : null;
      if (current && !current.message.state?.removed) setNewer(current.message);
      else setProblem(errorText(reason));
      setSaving(false);
    }
  }

  return (
    <form className="flex flex-col gap-2" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      {newer && (
        <Alert>
          <TriangleAlertIcon />
          <AlertTitle>Changed meanwhile</AlertTitle>
          <AlertDescription className="flex flex-col items-start gap-2">
            <span>This message was changed while you were editing it. Your text is not saved. It now says:</span>
            <span className="text-foreground wrap-anywhere">{newer.text}</span>
            <span className="flex gap-2">
              <Button type="button" size="xs" variant="outline" onClick={() => onDone(newer)}>Keep that version</Button>
              <Button type="button" size="xs" variant="outline" onClick={() => { setBase(newer); setNewer(undefined); }}>Go on with my text</Button>
            </span>
          </AlertDescription>
        </Alert>
      )}
      <Textarea aria-label="Edit message" autoFocus value={text} disabled={saving} onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => { if (event.key === "Escape") onDone(null); if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); if (!newer) void save(); } }} />
      {problem && <p role="alert" className="text-xs text-destructive">Not saved. {problem}</p>}
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={saving || !text.trim() || Boolean(newer)}>Save</Button>
        <Button type="button" size="sm" variant="ghost" onClick={() => onDone(null)}>Cancel</Button>
      </div>
    </form>
  );
}
