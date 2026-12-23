"use client";

import { useEffect, useRef } from "react";
import { getDocument } from "../../lib/api";
import type { Id } from "../../lib/contract";
import { formatDate } from "../format";
import { RichText } from "../rich-text";
import { ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

/** `quote` is text from the passage a link points at. That passage is marked and scrolled into view. */
export function DocumentPane({ documentId, quote }: { documentId: Id; quote: string | null }) {
  const { session, person } = useWorkspace();
  const viewerId = session?.viewer.id;
  const { data, error, reload } = useResource(viewerId ? `${viewerId}:${documentId}` : null, (signal) => getDocument(documentId, viewerId!, signal));
  const passage = useRef<HTMLDivElement>(null);
  useEffect(() => { passage.current?.scrollIntoView({ block: "center" }); }, [data, quote]);
  if (error) return <ErrorState title="This document did not load" message={error} onRetry={reload} />;
  if (!data) return <div className="p-4"><LoadingRows rows={4} label="Loading document" /></div>;
  // Documents repeat their title as the first heading.
  const body = data.body.replace(/^#\s+(.+)\n+/, (heading, title: string) => title.trim() === data.title ? "" : heading);
  const paragraphs = body.split(/\n{2,}/);
  const quoted = quote ? paragraphs.findIndex((paragraph) => paragraph.includes(quote)) : -1;
  return (
    <article tabIndex={0} aria-label={data.title} className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4 text-sm outline-none">
      <div>
        <h3 className="text-lg">{data.title}</h3>
        <p className="text-xs text-muted-foreground">{person(data.authorId)?.name ?? "Unknown person"}, {formatDate(data.ts)}</p>
      </div>
      {quoted < 0 ? <RichText text={body} /> : (
        <>
          {quoted > 0 && <RichText text={paragraphs.slice(0, quoted).join("\n\n")} />}
          <div ref={passage} aria-current="true" className="-mx-3 rounded-lg bg-accent px-3 py-2"><RichText text={paragraphs[quoted] ?? ""} /></div>
          {quoted < paragraphs.length - 1 && <RichText text={paragraphs.slice(quoted + 1).join("\n\n")} />}
        </>
      )}
    </article>
  );
}
