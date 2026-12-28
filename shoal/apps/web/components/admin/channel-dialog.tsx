"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@workspace/ui/components/dialog";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@workspace/ui/components/field";
import { Input } from "@workspace/ui/components/input";
import { changeChannel, type ChannelChange, type RemovalRequest } from "../../lib/api-actions";
import type { Channel } from "../../lib/contract";
import { plural } from "../format";
import { errorText } from "../use-resource";

export function ChannelDialog({ channel, onClose, onChanged, onRemove }: {
  channel: Channel; onClose: () => void; onChanged: (text: string) => void; onRemove: (removal: { rule: RemovalRequest; title: string; note: string }) => void;
}) {
  const [name, setName] = useState(channel.name);
  const [topic, setTopic] = useState(channel.topic);
  const [days, setDays] = useState(channel.retentionDays ? String(channel.retentionDays) : "");
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const archived = Boolean(channel.archivedTs);
  const chosenDays = days ? Number(days) : null;

  async function save(change: ChannelChange, text: string) {
    setBusy(true);
    setProblem(undefined);
    try {
      await changeChannel(channel.id, change);
      onChanged(text);
      onClose();
    } catch (reason) {
      setProblem(errorText(reason));
      setBusy(false);
    }
  }
  const changes: ChannelChange = {
    ...(name.trim() !== channel.name && { name: name.trim() }), ...(topic.trim() !== channel.topic && { topic: topic.trim() }), ...(chosenDays !== (channel.retentionDays ?? null) && { retentionDays: chosenDays }),
  };

  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Settings of {channel.name}</DialogTitle>
          <DialogDescription>{archived ? "This channel is archived. Restore it to change it or to find its messages." : "Changes apply to everybody."}</DialogDescription>
        </DialogHeader>
        {!archived && (
          <form id="channel-settings" onSubmit={(event) => { event.preventDefault(); void save(changes, `The settings of ${name.trim()} were saved.`); }}>
            <FieldGroup>
              <Field><FieldLabel htmlFor="channel-name">Name</FieldLabel><Input id="channel-name" value={name} onChange={(event) => setName(event.target.value)} /></Field>
              <Field><FieldLabel htmlFor="channel-topic">Topic</FieldLabel><Input id="channel-topic" value={topic} onChange={(event) => setTopic(event.target.value)} /></Field>
              <Field>
                <FieldLabel htmlFor="channel-days">Delete messages after this many days</FieldLabel>
                <Input id="channel-days" type="number" min={1} max={36500} placeholder="Keep forever" value={days} onChange={(event) => setDays(event.target.value)} />
                <FieldDescription>Applied every six hours. A thread goes when its last reply is old enough. Count first what is that old now.</FieldDescription>
              </Field>
              <Button type="button" size="sm" variant="outline" className="self-start" disabled={!chosenDays}
                onClick={() => onRemove({ rule: { kind: "expired", channelId: channel.id, days: chosenDays! }, title: `Delete messages older than ${plural(chosenDays!, "day")}?`, note: `This applies once, now, to ${channel.name}.` })}>Count and delete now</Button>
            </FieldGroup>
          </form>
        )}
        {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
        <DialogFooter className="sm:justify-between">
          <span className="flex flex-wrap gap-2">
            <Button variant="outline" disabled={busy} onClick={() => void save({ archived: !archived }, archived ? `${channel.name} is back.` : `${channel.name} is archived.`)}>{archived ? "Restore channel" : "Archive channel"}</Button>
            <Button variant="destructive" disabled={busy} onClick={() => onRemove({ rule: { kind: "channel", channelId: channel.id }, title: `Delete ${channel.name}?`, note: "The channel goes with everything in it, for all members." })}>Delete channel</Button>
          </span>
          {!archived && <Button type="submit" form="channel-settings" disabled={busy || !Object.keys(changes).length}>Save</Button>}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
