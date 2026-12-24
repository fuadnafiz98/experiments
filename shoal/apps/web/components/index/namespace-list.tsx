"use client";

import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { getNamespaces } from "../../lib/api-actions";
import { formatBytes, formatDateTime, formatNumber } from "../format";
import { ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";

const prefixes = [["shoal-", "All"], ["shoal-messages-", "Messages by year"], ["shoal-sandbox", "Agent drafts"]] as const;

/** Every namespace of Shoal in Reef, a page at a time: the live ones, copies in the making and leftovers. */
export function NamespaceList() {
  const [prefix, setPrefix] = useState<string>("shoal-");
  /** Where each page that was opened starts. The first one starts without a cursor. */
  const [cursors, setCursors] = useState<string[]>([]);
  const cursor = cursors.at(-1);
  const { data, previous, error, reload } = useResource(`${prefix} ${cursor ?? ""}`, (signal) => getNamespaces({ prefix, cursor }, signal), prefix);
  const page = data ?? previous;
  return (
    <section aria-label="All namespaces" className="flex flex-col gap-3">
      <Tabs value={prefix} onValueChange={(value) => { setPrefix(String(value)); setCursors([]); }} className="max-w-full overflow-x-auto">
        <TabsList aria-label="Which namespaces">{prefixes.map(([value, label]) => <TabsTrigger key={value} value={value}>{label}</TabsTrigger>)}</TabsList>
      </Tabs>
      {error ? <ErrorState title="The namespaces did not load" message={error} onRetry={reload} /> : !page ? <LoadingRows rows={5} label="Loading namespaces" />
        : !page.namespaces.length ? <p className="text-sm text-muted-foreground">There are none.</p> : (
          <Table>
            <TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Used for</TableHead><TableHead className="text-right">Rows</TableHead><TableHead className="text-right">Size</TableHead><TableHead className="hidden lg:table-cell">Copied from</TableHead><TableHead className="hidden text-right md:table-cell">Last write</TableHead></TableRow></TableHeader>
            <TableBody>
              {page.namespaces.map((item) => (
                <TableRow key={item.namespace}>
                  <TableCell><code>{item.namespace}</code></TableCell>
                  <TableCell><Badge variant="secondary">{item.use[0]!.toUpperCase() + item.use.slice(1)}</Badge> {item.holds !== item.namespace && item.holds}</TableCell>
                  <TableCell className="text-right">{formatNumber(item.documents)}</TableCell>
                  <TableCell className="text-right">{formatBytes(item.bytes)}</TableCell>
                  <TableCell className="hidden lg:table-cell">{item.parent && <code>{item.parent}</code>}</TableCell>
                  <TableCell className="hidden text-right md:table-cell">{item.lastWriteMs === null ? "Never" : formatDateTime(new Date(item.lastWriteMs).toISOString())}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      {(cursors.length > 0 || page?.nextCursor) && (
        <div className="flex gap-2">
          <Button size="sm" variant="outline" disabled={!cursors.length} onClick={() => setCursors(cursors.slice(0, -1))}>Previous page</Button>
          <Button size="sm" variant="outline" disabled={!page?.nextCursor} onClick={() => setCursors([...cursors, page!.nextCursor!])}>Next page</Button>
        </div>
      )}
    </section>
  );
}
