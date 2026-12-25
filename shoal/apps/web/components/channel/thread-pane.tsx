"use client";

import { Badge } from "@workspace/ui/components/badge";
import { Marker, MarkerContent } from "@workspace/ui/components/marker";
import { Skeleton } from "@workspace/ui/components/skeleton";
import { useEffect, useRef } from "react";
import { InlineText } from "../rich-text";
import type { Id, Message, Thread } from "../../lib/contract";
import { plural } from "../format";
import { ErrorState, LoadingRows } from "../states";
import { useWorkspace } from "../workspace-provider";
import { Composer } from "./composer";
import { type MessageHandlers, MessageRow } from "./message-row";
import { ThreadActions } from "./thread-actions";

export function ThreadPane({ thread, error, onRetry, target, onPosted, onOpenDocument, archived, onThreadChanged, onMoved, onChanged, onRemoved }: MessageHandlers & {
  thread: Thread | undefined; error: string | undefined; onRetry: () => void; target: Id | null;
  onPosted: (message: Message) => void; onOpenDocument: (id: Id) => void;
  archived: boolean; onThreadChanged: () => void; onMoved: (channelId: Id) => void;
}) {
  const { person } = useWorkspace();
  const list = useRef<HTMLDivElement>(null);
  const threadId = thread?.id;
  useEffect(() => {
    if (threadId && target) list.current?.querySelector("[aria-current=true]")?.scrollIntoView({ block: "center" });
  }, [threadId, target]);

  if (error) return <ErrorState title="This thread did not load" message={error} onRetry={onRetry} />;
  if (!thread) return <div className="flex flex-col gap-6 p-4"><Skeleton className="h-14 w-full" /><LoadingRows rows={3} label="Loading thread" avatar /></div>;

  const row = (message: Message) => <MessageRow key={message.id} message={message} author={person(message.authorId)} highlighted={message.id === target} onOpenDocument={onOpenDocument} onChanged={onChanged} onRemoved={onRemoved} />;
  return (
    <>
      <div ref={list} tabIndex={0} role="region" aria-label="Thread messages" className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto p-1 pb-4 outline-none">
        {thread.summary && (
          <div className="m-2 flex flex-col items-start gap-2 rounded-lg bg-panel p-3">
            <Badge variant="outline">{thread.status === "open" ? "Open" : "Resolved"}</Badge>
            <p className="text-sm text-muted-foreground"><InlineText text={thread.summary} /></p>
            {!archived && <ThreadActions key={thread.id} thread={thread} onChanged={onThreadChanged} onMoved={onMoved} />}
          </div>
        )}
        {row(thread.root)}
        <Marker variant="separator" className="px-3 py-2"><MarkerContent className="text-xs">{thread.replies.length ? plural(thread.replies.length, "reply", "replies") : "No replies yet"}</MarkerContent></Marker>
        {thread.replies.map(row)}
      </div>
      {!archived && <Composer channelId={thread.channelId} threadId={thread.id} label="Reply in this thread" onPosted={onPosted} />}
    </>
  );
}
