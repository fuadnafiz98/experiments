import Link from "next/link";
import type { MemoryRecord } from "../../lib/contract";
import { formatDate, recordHref, recordInListHref } from "../format";
import { InlineText } from "../rich-text";
import type { Replacements } from "./replacements";

export interface RecordListProps { records: MemoryRecord[]; replacements: Replacements; linked: string | null; onReplaced: () => void }

/** Leads to the other decision in the list, or to its conversation when the filters hide it. */
export function ReplacementLink({ record, records, replacements }: { record: MemoryRecord; records: MemoryRecord[]; replacements: Replacements }) {
  const next = replacements.replacedBy.get(record.id);
  const earlier = replacements.replaces.get(record.id);
  if (!next && !earlier) return null;
  const line = (label: string, other: MemoryRecord) => (
    <p className="text-xs whitespace-normal text-muted-foreground">
      {label} <Link href={records.some(({ id }) => id === other.id) ? recordInListHref(other.id) : recordHref(other)} scroll={false} className="rounded-sm text-foreground underline underline-offset-3 outline-none focus-visible:ring-2 focus-visible:ring-ring/25"><InlineText text={other.statement} /></Link> ({formatDate(other.ts)})
    </p>
  );
  return <>{next && line("Replaced by", next)}{earlier && line("Replaces", earlier)}</>;
}
