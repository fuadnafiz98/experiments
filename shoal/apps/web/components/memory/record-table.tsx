import Link from "next/link";
import { Button } from "@workspace/ui/components/button";
import { ArrowRightIcon } from "@workspace/ui/components/icons";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { channelLabel } from "../channel-name";
import { formatDate, recordHref } from "../format";
import { KindBadge, StatusBadge } from "../kind-badge";
import { InlineText } from "../rich-text";
import { useWorkspace } from "../workspace-provider";
import { ReplaceDecision } from "./replace-decision";
import { ReplacementLink, type RecordListProps } from "./replacement-link";

export function RecordTable({ records, replacements, linked, onReplaced }: RecordListProps) {
  const { channel, person } = useWorkspace();
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="pl-4">Record</TableHead>
          <TableHead>Kind</TableHead>
          <TableHead className="hidden md:table-cell">Status</TableHead>
          <TableHead className="hidden lg:table-cell">Channel</TableHead>
          <TableHead className="hidden lg:table-cell">Owner</TableHead>
          <TableHead className="hidden sm:table-cell">Date</TableHead>
          <TableHead className="pr-4"><span className="sr-only">Source</span></TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {records.map((record) => (
          <TableRow key={record.id} id={`record-${record.id}`} data-state={record.id === linked ? "selected" : undefined} aria-current={record.id === linked || undefined}>
            <TableCell className="min-w-40 pl-4 whitespace-normal">
              <div className="flex max-w-2xl flex-col gap-1">
                <span className={record.status === "superseded" ? "text-muted-foreground line-through" : undefined}><InlineText text={record.statement} /></span>
                <span className="text-xs text-muted-foreground sm:hidden">{formatDate(record.ts)}</span>
                <ReplacementLink record={record} records={records} replacements={replacements} />
              </div>
            </TableCell>
            <TableCell><KindBadge kind={record.kind} /></TableCell>
            <TableCell className="hidden md:table-cell"><StatusBadge status={record.status} /></TableCell>
            <TableCell className="hidden lg:table-cell">{channelLabel(channel(record.channelId))}</TableCell>
            <TableCell className="hidden lg:table-cell">{person(record.ownerId)?.name ?? "No owner"}</TableCell>
            <TableCell className="hidden tabular-nums sm:table-cell">{formatDate(record.ts)}</TableCell>
            <TableCell className="pr-4 text-right">
              <ReplaceDecision record={record} onReplaced={onReplaced} />
              <Button variant="ghost" size="icon-sm" nativeButton={false} aria-label={`Open the conversation for: ${record.statement}`} render={<Link href={recordHref(record)} />}><ArrowRightIcon /></Button>
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
