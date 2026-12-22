import { Bubble, BubbleContent } from "@workspace/ui/components/bubble";
import { Button } from "@workspace/ui/components/button";
import { Message as MessageLayout, MessageAvatar, MessageContent, MessageFooter, MessageHeader } from "@workspace/ui/components/message";
import type { Id, Message, Person } from "../../lib/contract";
import { formatDateTime, formatTime, plural } from "../format";
import { KindBadge } from "../kind-badge";
import { PersonAvatar } from "../person-avatar";
import { RichText } from "../rich-text";
import { DocumentAttachment } from "./document-attachment";

export function MessageRow({ message, author, highlighted, onOpenThread, onOpenDocument }: {
  message: Message; author: Person | undefined; highlighted: boolean;
  onOpenThread?: (id: Id) => void; onOpenDocument: (id: Id) => void;
}) {
  const { kind, documentId, replyCount } = message;
  return (
    <article
      aria-label={`${author?.name ?? "Unknown person"}, ${formatDateTime(message.ts)}`}
      aria-current={highlighted || undefined}
      className="rounded-lg px-3 py-2 aria-[current=true]:bg-accent"
    >
      <MessageLayout className="gap-3">
        <MessageAvatar className="self-start group-has-data-[slot=message-footer]/message:translate-y-0"><PersonAvatar person={author} /></MessageAvatar>
        <MessageContent className="gap-1">
          <MessageHeader className="h-5 gap-2">
            <span className="truncate text-sm font-semibold text-title">{author?.name ?? "Unknown person"}</span>
            <time dateTime={message.ts} title={formatDateTime(message.ts)} className="shrink-0 tabular-nums">{formatTime(message.ts)}</time>
            {kind !== "message" && <KindBadge kind={kind} />}
          </MessageHeader>
          <Bubble variant="ghost"><BubbleContent><RichText text={message.text} /></BubbleContent></Bubble>
          {documentId && <DocumentAttachment documentId={documentId} onOpen={onOpenDocument} />}
          {onOpenThread && (
            <MessageFooter><Button variant="link" size="xs" className="px-0 text-muted-foreground" onClick={() => onOpenThread(message.id)}>{replyCount > 0 ? plural(replyCount, "reply", "replies") : "Reply"}</Button></MessageFooter>
          )}
        </MessageContent>
      </MessageLayout>
    </article>
  );
}
