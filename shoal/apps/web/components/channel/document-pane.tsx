"use client";

import { getDocument } from "../../lib/api";
import type { Id } from "../../lib/contract";
import { formatDate } from "../format";
import { RichText } from "../rich-text";
import { ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

export function DocumentPane({ documentId }: { documentId: Id }) {
  const { session, person } = useWorkspace();
  const viewerId = session?.viewer.id;
  const { data, error, reload } = useResource(viewerId ? `${viewerId}:${documentId}` : null, (signal) => getDocument(documentId, viewerId!, signal));
  if (error) return <ErrorState title="This document did not load" message={error} onRetry={reload} />;
  if (!data) return <div className="p-4"><LoadingRows rows={4} label="Loading document" /></div>;
  // Documents repeat their title as the first heading.
  const body = data.body.replace(/^#\s+(.+)\n+/, (heading, title: string) => title.trim() === data.title ? "" : heading);
  return (
    <article tabIndex={0} aria-label={data.title} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 text-sm outline-none">
      <div>
        <h3 className="text-lg">{data.title}</h3>
        <p className="text-xs text-muted-foreground">{person(data.authorId)?.name ?? "Unknown person"}, {formatDate(data.ts)}</p>
      </div>
      <RichText text={body} />
    </article>
  );
}
