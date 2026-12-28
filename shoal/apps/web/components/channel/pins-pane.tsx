"use client";

import { BookmarkIcon } from "@workspace/ui/components/icons";
import { getPins } from "../../lib/api-actions";
import type { Id, Message } from "../../lib/contract";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";
import { MessageRow } from "./message-row";

/**
 * Shows the pinned messages of a channel.
 * `version` has to change when a pinned message in the channel's list does, so that the pins load again.
 */
export function PinsPane({ channelId, version, onOpenThread, onOpenDocument, onChanged, onRemoved }: {
  channelId: Id; version: string; onOpenThread: (id: Id) => void; onOpenDocument: (id: Id) => void; onChanged?: (message: Message) => void; onRemoved?: (id: Id) => void;
}) {
  const { person } = useWorkspace();
  const { data: current, previous, error, reload } = useResource(`pins:${channelId}:${version}`, (signal) => getPins(channelId, signal), channelId);
  const data = current ?? previous;
  if (error) return <ErrorState title="Pinned messages did not load" message={error} onRetry={reload} />;
  if (!data) return <div className="p-4"><LoadingRows rows={3} label="Loading pinned messages" avatar /></div>;
  if (!data.messages.length) return <EmptyState icon={BookmarkIcon} title="Nothing is pinned" description="Pin a message from its menu to keep it at hand for everybody in the channel." />;
  return (
    <div tabIndex={0} role="region" aria-label="Pinned messages" className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto p-1 pb-4 outline-none">
      {data.messages.map((message) => (
        <MessageRow key={message.id} message={message} author={person(message.authorId)} highlighted={false} onOpenThread={(id) => onOpenThread(message.threadId ?? id)} onOpenDocument={onOpenDocument}
          onChanged={onChanged && ((changed) => { onChanged(changed); reload(); })} onRemoved={onRemoved && ((id) => { onRemoved(id); reload(); })} />
      ))}
    </div>
  );
}
