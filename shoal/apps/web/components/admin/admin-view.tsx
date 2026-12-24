"use client";

import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { HistoryIcon, Settings2Icon } from "@workspace/ui/components/icons";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { getAudit, type RemovalRequest } from "../../lib/api-actions";
import type { AuditEntry, Channel, Id } from "../../lib/contract";
import { ChannelMark } from "../channel-name";
import { formatDateTime, formatNumber, plural } from "../format";
import { PageHeader } from "../page-header";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";
import { ChannelDialog } from "./channel-dialog";
import { RemovalDialog } from "./removal-dialog";

interface Removal { rule: RemovalRequest; title: string; note: string }

export function AdminView() {
  const { session, error, reload } = useWorkspace();
  return (
    <>
      <PageHeader title="Channels and data" description="Rename, archive and delete, with a record of who did it" />
      <div tabIndex={0} role="region" aria-label="Channels and data" className="flex min-h-0 flex-1 flex-col gap-8 overflow-y-auto p-4 outline-none sm:p-6">
        {error ? <ErrorState title="Shoal did not load" message={error} onRetry={reload} />
          : !session ? <LoadingRows rows={6} label="Loading channels" />
            : !session.isAdministrator ? <EmptyState icon={Settings2Icon} title="Only administrators can see this page" description="It changes channels for everybody." /> : <Management />}
      </div>
    </>
  );
}

function Management() {
  const { session, reload } = useWorkspace();
  const [edited, setEdited] = useState<Channel>();
  const [removal, setRemoval] = useState<Removal>();
  const [person, setPerson] = useState("");
  const [note, setNote] = useState("");
  const audit = useResource("audit", getAudit);
  const channels = session!.channels.filter(({ kind }) => kind !== "dm");
  const nameOf = (id: Id) => session!.people.find((item) => item.id === id)?.name ?? "Unknown person";

  const changed = (text: string) => { setNote(text); reload(); audit.reload(); };

  return (
    <>
      <p role="status" className="-mb-4 min-h-5 text-sm text-muted-foreground">{note}</p>
      <section aria-labelledby="channels" className="flex flex-col gap-2">
        <h2 id="channels" className="text-sm">Channels you can read</h2>
        <Table>
          <TableHeader><TableRow><TableHead>Channel</TableHead><TableHead className="text-right">Messages</TableHead><TableHead className="hidden sm:table-cell">Keeps messages</TableHead><TableHead className="text-right"><span className="sr-only">Actions</span></TableHead></TableRow></TableHeader>
          <TableBody>
            {channels.map((channel) => (
              <TableRow key={channel.id}>
                <TableCell><span className="flex items-center gap-1.5 [&_svg]:size-4"><ChannelMark kind={channel.kind} />{channel.name}{channel.archivedTs && <Badge variant="outline">Archived</Badge>}</span></TableCell>
                <TableCell className="text-right">{formatNumber(channel.messageCount)}</TableCell>
                <TableCell className="hidden sm:table-cell">{channel.retentionDays ? plural(channel.retentionDays, "day") : "Forever"}</TableCell>
                <TableCell className="text-right">
                  <Button size="sm" variant="outline" aria-label={`Settings of ${channel.name}`} onClick={() => { setNote(""); setEdited(channel); }}>Settings</Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </section>
      <section aria-labelledby="person" className="flex flex-col gap-2">
        <h2 id="person" className="text-sm">Messages of one person</h2>
        <p className="text-sm text-muted-foreground">When somebody asks for it, delete what they wrote in the channels that you can read. Documents that they shared stay.</p>
        <div className="flex gap-2">
          <NativeSelect aria-label="Person" className="w-56" value={person} onChange={(event) => setPerson(event.target.value)}>
            <NativeSelectOption value="">Choose a person</NativeSelectOption>
            {session!.people.map(({ id, name }) => <NativeSelectOption key={id} value={id}>{name}</NativeSelectOption>)}
          </NativeSelect>
          <Button variant="outline" disabled={!person} onClick={() => setRemoval({ rule: { kind: "person", ofPersonId: person }, title: `Delete the messages of ${nameOf(person)}?`, note: "They disappear from the app, the search and the memory. Earlier backups keep their copies." })}>Count messages</Button>
        </div>
      </section>
      <section aria-labelledby="audit" className="flex flex-col gap-2">
        <h2 id="audit" className="text-sm">What was changed</h2>
        {audit.error ? <ErrorState title="The record did not load" message={audit.error} onRetry={audit.reload} /> : !audit.data ? <LoadingRows rows={3} label="Loading the record" />
          : !audit.data.entries.length ? <EmptyState icon={HistoryIcon} title="Nothing yet" description="Removals and changed channels are listed here with the person who made them." /> : (
            <Table>
              <TableHeader><TableRow><TableHead>When</TableHead><TableHead>What</TableHead><TableHead className="hidden sm:table-cell">Channel</TableHead><TableHead>Who</TableHead></TableRow></TableHeader>
              <TableBody>
                {audit.data.entries.map((entry) => (
                  <TableRow key={entry.id}>
                    <TableCell>{formatDateTime(entry.ts)}</TableCell>
                    <TableCell className="whitespace-normal">{describe(entry, nameOf)}</TableCell>
                    <TableCell className="hidden sm:table-cell">{entry.hidden ? "A private channel" : entry.channel?.name ?? ""}</TableCell>
                    <TableCell>{nameOf(entry.personId)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
      </section>
      {edited && <ChannelDialog channel={edited} onClose={() => setEdited(undefined)} onChanged={changed} onRemove={(next) => { setEdited(undefined); setRemoval(next); }} />}
      {removal && <RemovalDialog {...removal} onClose={() => setRemoval(undefined)} onRemoved={(messages) => changed(`${plural(messages, "message")} deleted.`)} />}
    </>
  );
}

function describe({ action, detail }: AuditEntry, nameOf: (id: Id) => string): string {
  const parts = [
    typeof detail.messages === "number" && plural(detail.messages, "message"), typeof detail.of === "string" && `written by ${nameOf(detail.of)}`,
    typeof detail.days === "number" && `after ${plural(detail.days, "day")}`, detail.days === null && "keeps everything", typeof detail.to === "string" && `to ${detail.to}`,
    typeof detail.attribute === "string" && `${detail.option} of ${detail.attribute} in ${detail.scope}: ${detail.value}`,
    detail.onlyReadable === true && "only in channels that this administrator could read",
  ].filter(Boolean);
  return `${action[0]!.toUpperCase()}${action.slice(1)}${parts.length ? `: ${parts.join(", ")}` : ""}`;
}
