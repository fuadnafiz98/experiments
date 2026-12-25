"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";
import { Button } from "@workspace/ui/components/button";
import { BookmarkIcon, BotIcon, UsersIcon } from "@workspace/ui/components/icons";
import { getThread } from "../../lib/api";
import type { Id, Message } from "../../lib/contract";
import { AgentChat } from "../agent/agent-chat";
import { ChannelMark, channelLabel } from "../channel-name";
import { channelHref, formatNumber, type ChannelPane } from "../format";
import { PageHeader } from "../page-header";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";
import { Composer } from "./composer";
import { DocumentPane } from "./document-pane";
import { MessageList } from "./message-list";
import { PinsPane } from "./pins-pane";
import { WithSidePane } from "./side-pane";
import { ThreadPane } from "./thread-pane";
import { useChannelMessages } from "./use-channel-messages";

export function ChannelView({ channelId }: { channelId: Id }) {
  const { session, error, reload, channel: findChannel } = useWorkspace();
  const channel = findChannel(channelId);
  if (error) return <><PageHeader title="Channel" /><ErrorState title="Shoal did not load" message={error} onRetry={reload} /></>;
  if (session && !channel) {
    return (
      <>
        <PageHeader title="Channel" />
        <EmptyState icon={UsersIcon} title="You cannot read this channel" description={`${session.viewer.name} is not a member. Pick another channel, or ask a member to add you.`} />
      </>
    );
  }
  return <OpenChannel channelId={channelId} />;
}

function OpenChannel({ channelId }: { channelId: Id }) {
  const router = useRouter();
  const params = useSearchParams();
  const { session, channel: findChannel } = useWorkspace();
  const channel = findChannel(channelId);
  const viewerId = session?.viewer.id;
  const target = params.get("m");
  const threadId = params.get("thread");
  const documentId = params.get("document");
  const asking = params.has("ask");
  const readingPins = params.has("pins");
  const archived = Boolean(channel?.archivedTs);

  // The channel lists the first message of each thread, which shares the thread's id, so a link to a reply opens the list there.
  const anchor = target ? threadId ?? target : null;
  const { loaded, error, olderError, loadOlder, add, change, refresh, showLatest, retry } = useChannelMessages(channelId, viewerId, anchor);

  // A message without replies is not a thread yet. Replying to it starts one.
  const unanswered = loaded?.messages.find((message) => message.id === threadId && message.replyCount === 0);
  const thread = useResource(viewerId && threadId && !unanswered ? `${viewerId}:${threadId}` : null, (signal) => getThread(threadId!, signal));
  const openedThread = unanswered ? { id: unanswered.id, channelId, root: unanswered, replies: [], summary: "", status: "open" as const } : thread.data;

  const show = useCallback((pane: ChannelPane) => router.replace(channelHref(channelId, pane), { scroll: false }), [router, channelId]);
  const openThread = useCallback((id: Id) => show({ thread: id }), [show]);
  const openDocument = useCallback((id: Id) => show({ document: id }), [show]);

  function onPosted(message: Message) {
    if (loaded?.hasNewer) showLatest();
    else add(message, null);
    if (target) router.replace(channelHref(channelId), { scroll: false });
  }

  const pinned = (loaded?.messages ?? []).filter(({ state }) => state?.pinned).map(({ id, state }) => `${id}.${state!.version}.${state!.reactions.length}`).join();
  // Nothing in an archived channel can be changed.
  const handlers = archived ? {} : { onChanged: change, onRemoved: refresh };
  const threadHandlers = archived ? {} : {
    onChanged: (message: Message) => { change(message); thread.reload(); },
    onRemoved: (id: Id) => { refresh(id); if (id !== threadId) refresh(threadId!); if (id === threadId && !openedThread?.replies.length) show(null); else thread.reload(); },
  };

  const pane = threadId ? (
    <ThreadPane thread={openedThread} error={thread.error} onRetry={thread.reload} target={target} onOpenDocument={openDocument}
      onPosted={(message) => { add(message, threadId); thread.reload(); }}
      archived={archived} onThreadChanged={thread.reload} onMoved={(id) => router.push(channelHref(id, { thread: threadId }, threadId))} {...threadHandlers} />
  ) : readingPins ? <PinsPane channelId={channelId} version={pinned} onOpenThread={openThread} onOpenDocument={openDocument} {...handlers} />
    : documentId ? <DocumentPane key={documentId} documentId={documentId} quote={params.get("quote")} />
    : asking && channel ? <AgentChat channel={channel} /> : null;
  const paneTitle = threadId ? "Thread" : readingPins ? "Pinned messages" : documentId ? "Document" : "Ask about this channel";

  return (
    <WithSidePane title={paneTitle} pane={pane} onClose={() => show(null)}>
      <PageHeader
        title={channel ? <><ChannelMark kind={channel.kind} />{channel.name}</> : "Channel"}
        description={channel?.topic}
      >
        {channel && <span className="hidden items-center gap-1 px-2 text-xs text-muted-foreground tabular-nums sm:flex"><UsersIcon className="size-4" aria-hidden="true" />{formatNumber(channel.memberCount)}<span className="sr-only">members</span></span>}
        <Button variant="outline" size="icon-sm" aria-pressed={readingPins} aria-label="Pinned messages" title="Pinned messages" onClick={() => show(readingPins ? null : { pins: true })}><BookmarkIcon /></Button>
        <Button variant="outline" size="sm" aria-pressed={asking} aria-label="Ask about this channel" onClick={() => show(asking ? null : { ask: true })}>
          <BotIcon />Ask<span className="hidden lg:inline">about this channel</span>
        </Button>
      </PageHeader>
      {error ? <ErrorState title="Messages did not load" message={error} onRetry={retry} />
        : !loaded ? <div className="flex-1 overflow-hidden px-4 pt-14 sm:px-6"><LoadingRows rows={8} label="Loading messages" avatar /></div>
          : <MessageList key={loaded.generation} messages={loaded.messages} hasMore={loaded.hasMore} hasNewer={loaded.hasNewer} olderError={olderError} target={anchor}
              onLoadOlder={loadOlder} onShowLatest={() => { showLatest(); show(null); }} onOpenThread={openThread} onOpenDocument={openDocument} {...handlers} />}
      {archived ? <p className="shrink-0 border-t p-4 text-center text-sm text-muted-foreground">This channel is archived. You can read it, but not write in it or find it in search.</p>
        : <Composer channelId={channelId} label={channel ? `Message ${channelLabel(channel)}` : "Message"} onPosted={onPosted} />}
    </WithSidePane>
  );
}
