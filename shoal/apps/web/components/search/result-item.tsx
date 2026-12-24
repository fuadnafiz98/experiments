import Link from "next/link";
import { Badge } from "@workspace/ui/components/badge";
import { FileIcon } from "@workspace/ui/components/icons";
import { Item, ItemContent, ItemDescription, ItemMedia, ItemTitle } from "@workspace/ui/components/item";
import type { SearchHit } from "../../lib/contract";
import { channelLabel } from "../channel-name";
import { formatDate, sourceHref } from "../format";
import { isKind, KindBadge, StatusBadge } from "../kind-badge";
import { PersonAvatar } from "../person-avatar";
import { Highlighted } from "../rich-text";
import { useWorkspace } from "../workspace-provider";

export function ResultItem({ hit, compact = false }: { hit: SearchHit; compact?: boolean }) {
  const { person, channel } = useWorkspace();
  const author = person(hit.authorId);
  const title = hit.scope === "messages" ? author?.name ?? hit.title : hit.title;
  const source = [hit.scope !== "messages" && author?.name, channelLabel(channel(hit.channelId)), formatDate(hit.ts)].filter(Boolean).join(", ");
  return (
    <Item size={compact ? "sm" : "default"} className="px-2 sm:px-3" render={<Link href={sourceHref(hit)} />}>
      <ItemMedia>{hit.scope === "documents" ? <span className="flex size-8 items-center justify-center"><FileIcon className="size-4" /></span> : <PersonAvatar person={author} />}</ItemMedia>
      <ItemContent className="min-w-0">
        <ItemTitle className="flex w-full min-w-0">
          <span className="truncate">{title}</span>
          {isKind(hit.kind) && <KindBadge kind={hit.kind} />}
          {hit.replaced && <StatusBadge status="superseded" />}
          {hit.weak && <Badge variant="outline" title="Shares only common words with your search" className="shrink-0 text-muted-foreground">Weak match</Badge>}
        </ItemTitle>
        <ItemDescription className={`${compact ? "line-clamp-2" : "line-clamp-3"} text-foreground`}><Highlighted snippet={hit.snippet} /></ItemDescription>
        <p className="text-xs text-muted-foreground">{source}</p>
      </ItemContent>
    </Item>
  );
}
