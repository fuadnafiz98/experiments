"use client";

import Link from "next/link";
import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Item, ItemActions, ItemContent } from "@workspace/ui/components/item";
import { decideDraft, getDrafts } from "../../lib/api-actions";
import type { Draft, Id } from "../../lib/contract";
import { channelLabel } from "../channel-name";
import { formatDate, plural, recordHref } from "../format";
import { KindBadge } from "../kind-badge";
import { InlineText } from "../rich-text";
import { errorText, useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

/**
 * Shows what the agent proposes to remember.
 * Drafts are kept apart from the memory, so neither search nor the agent's answers use them until somebody accepts them.
 */
export function DraftList({ viewerId, onAccepted }: { viewerId: Id; onAccepted: () => void }) {
  const { data, error, reload } = useResource(`drafts:${viewerId}`, getDrafts);
  if (error) return <p role="alert" className="border-b p-4 text-sm text-destructive">The proposals of the agent did not load. {error}</p>;
  if (!data?.drafts.length) return null;
  return (
    <section aria-labelledby="drafts" className="flex shrink-0 flex-col gap-2 border-b p-4">
      <h2 id="drafts" className="text-sm">{plural(data.drafts.length, "record")} proposed by the agent</h2>
      <p className="text-xs text-muted-foreground">Search and the agent do not use them until somebody accepts them.</p>
      {data.drafts.map((draft) => <ProposedRecord key={draft.record.id} draft={draft} onDecided={(accepted) => { reload(); if (accepted) onAccepted(); }} />)}
    </section>
  );
}

function ProposedRecord({ draft: { record, draftedBy, similar }, onDecided }: { draft: Draft; onDecided: (accepted: boolean) => void }) {
  const { channel, person } = useWorkspace();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string>();
  function decide(accept: boolean) {
    setBusy(true);
    decideDraft(record.id, { accept, revision: record.revision ?? 1 }).then(() => onDecided(accept), (reason: unknown) => { setProblem(errorText(reason)); setBusy(false); });
  }
  return (
    <Item variant="outline" className="items-start">
      <ItemContent className="min-w-0">
        <div className="flex flex-wrap items-center gap-2"><KindBadge kind={record.kind} /><span className="text-xs text-muted-foreground">{formatDate(record.ts)}</span></div>
        <p><InlineText text={record.statement} /></p>
        <p className="text-xs text-muted-foreground">
          {person(record.ownerId)?.name ?? "Somebody"} wrote it in <Link href={recordHref(record)} className="text-foreground underline underline-offset-3">{channelLabel(channel(record.channelId))}</Link>. {person(draftedBy)?.name ?? "Somebody"} asked the agent to read the thread.
        </p>
        {similar.length > 0 && <p className="text-xs text-muted-foreground">Already in the memory, maybe related: {similar.map((item) => item.statement).join(" / ")}</p>}
        {problem && <p role="alert" className="text-xs text-destructive">{problem}</p>}
      </ItemContent>
      <ItemActions><Button size="sm" variant="outline" disabled={busy} onClick={() => decide(true)}>Accept</Button><Button size="sm" variant="ghost" disabled={busy} onClick={() => decide(false)}>Discard</Button></ItemActions>
    </Item>
  );
}
