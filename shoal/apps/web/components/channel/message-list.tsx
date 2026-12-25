"use client";

import { useEffect, useRef } from "react";
import { Button } from "@workspace/ui/components/button";
import { ArrowDownIcon, SendIcon } from "@workspace/ui/components/icons";
import { Marker, MarkerContent } from "@workspace/ui/components/marker";
import {
  MessageScroller, MessageScrollerButton, MessageScrollerContent, MessageScrollerItem, MessageScrollerProvider, MessageScrollerViewport, useMessageScroller,
} from "@workspace/ui/components/message-scroller";
import { Spinner } from "@workspace/ui/components/spinner";
import type { Id, Message } from "../../lib/contract";
import { formatDay } from "../format";
import { EmptyState } from "../states";
import { useWorkspace } from "../workspace-provider";
import { type MessageHandlers, MessageRow } from "./message-row";

interface MessageListProps extends MessageHandlers {
  messages: Message[]; hasMore: boolean; hasNewer: boolean; olderError: string | undefined; target: Id | null;
  onLoadOlder: () => void; onShowLatest: () => void; onOpenThread: (id: Id) => void; onOpenDocument: (id: Id) => void;
}

/**
 * Shows the messages of a channel in a scroller.
 * The scroller keeps its place when older messages arrive only if the first child of its content changes, so anything above the list has to
 * stay outside of that content.
 */
export function MessageList(props: MessageListProps) {
  if (!props.messages.length) return <EmptyState icon={SendIcon} title="No messages yet" description="Write the first message in this channel." />;
  return (
    <MessageScrollerProvider defaultScrollPosition="end" autoScroll={!props.hasNewer}>
      <MessageScroller>
        <Messages {...props} />
        {props.hasNewer
          ? <Button size="sm" variant="outline" className="absolute inset-x-0 bottom-4 mx-auto w-fit" onClick={props.onShowLatest}><ArrowDownIcon />Go to latest messages</Button>
          : <MessageScrollerButton aria-label="Scroll to the latest message" />}
      </MessageScroller>
    </MessageScrollerProvider>
  );
}

function Messages({ messages, hasMore, olderError, target, onLoadOlder, onOpenThread, onOpenDocument, onChanged, onRemoved }: MessageListProps) {
  const { person } = useWorkspace();
  const { scrollToMessage } = useMessageScroller();
  const top = useRef<HTMLDivElement>(null);
  const viewport = useRef<HTMLDivElement>(null);

  const targetShown = target !== null && messages.some((message) => message.id === target);
  useEffect(() => {
    if (target && targetShown) scrollToMessage(target, { align: "center", behavior: "instant" });
  }, [target, targetShown, scrollToMessage]);

  useEffect(() => {
    if (!top.current || !hasMore || olderError) return;
    const observer = new IntersectionObserver(([entry]) => { if (entry?.isIntersecting) onLoadOlder(); }, { root: viewport.current, rootMargin: "400px 0px 0px" });
    observer.observe(top.current);
    return () => observer.disconnect();
  }, [hasMore, olderError, onLoadOlder]);

  return (
    <MessageScrollerViewport ref={viewport} preserveScrollOnPrepend aria-label="Messages" tabIndex={0}>
      <div ref={top} className="flex h-12 shrink-0 items-center justify-center text-xs text-muted-foreground">
        {olderError ? <Button size="xs" variant="outline" onClick={onLoadOlder}>Older messages did not load. Try again</Button>
          : hasMore ? <Spinner aria-label="Loading older messages" /> : "This is the start of the channel."}
      </div>
      <MessageScrollerContent className="gap-1 px-1 pb-4 sm:px-3">
        {messages.map((message, index) => {
          const day = formatDay(message.ts);
          const previous = messages[index - 1];
          return (
            <MessageScrollerItem key={message.id} messageId={message.id}>
              {(!previous || formatDay(previous.ts) !== day) && <Marker variant="separator" className="px-3 py-3"><MarkerContent className="text-xs font-medium">{day}</MarkerContent></Marker>}
              <MessageRow message={message} author={person(message.authorId)} highlighted={message.id === target} onOpenThread={onOpenThread} onOpenDocument={onOpenDocument} onChanged={onChanged} onRemoved={onRemoved} />
            </MessageScrollerItem>
          );
        })}
      </MessageScrollerContent>
    </MessageScrollerViewport>
  );
}
