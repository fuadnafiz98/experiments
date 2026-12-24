import Link from "next/link";
import { Button } from "@workspace/ui/components/button";
import { Item, ItemActions, ItemContent } from "@workspace/ui/components/item";
import { Marker, MarkerContent } from "@workspace/ui/components/marker";
import type { MemoryRecord } from "../../lib/contract";
import { channelLabel } from "../channel-name";
import { formatDate, recordHref } from "../format";
import { KindBadge, StatusBadge } from "../kind-badge";
import { InlineText } from "../rich-text";
import { useWorkspace } from "../workspace-provider";
import { ReplaceDecision } from "./replace-decision";
import { ReplacementLink, type RecordListProps } from "./replacement-link";

const month = new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" });

export function RecordTimeline({ records, replacements, linked, onReplaced }: RecordListProps) {
  const { channel, person } = useWorkspace();
  const months = new Map<string, MemoryRecord[]>();
  for (const record of [...records].sort((a, b) => b.ts.localeCompare(a.ts))) {
    const label = month.format(new Date(record.ts));
    months.set(label, [...months.get(label) ?? [], record]);
  }
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 p-4 sm:p-6">
      {[...months].map(([label, entries]) => (
        <section key={label} aria-label={label} className="flex flex-col gap-2">
          <Marker variant="border"><MarkerContent>{label}</MarkerContent></Marker>
          {entries.map((record) => (
            <Item key={record.id} id={`record-${record.id}`} variant={record.id === linked ? "muted" : "default"} aria-current={record.id === linked || undefined} className="flex-nowrap items-start">
              <ItemContent className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <KindBadge kind={record.kind} /><StatusBadge status={record.status} />
                  <span className="text-xs text-muted-foreground tabular-nums">{formatDate(record.ts)}</span>
                </div>
                <p className={record.status === "superseded" ? "text-muted-foreground line-through" : undefined}><InlineText text={record.statement} /></p>
                <ReplacementLink record={record} records={records} replacements={replacements} />
                <p className="text-xs text-muted-foreground">{person(record.ownerId)?.name ?? "No owner"} in {channelLabel(channel(record.channelId))}</p>
              </ItemContent>
              <ItemActions><ReplaceDecision record={record} onReplaced={onReplaced} /><Button variant="outline" size="sm" nativeButton={false} aria-label={`Open the conversation for: ${record.statement}`} render={<Link href={recordHref(record)} />}>View source</Button></ItemActions>
            </Item>
          ))}
        </section>
      ))}
    </div>
  );
}
