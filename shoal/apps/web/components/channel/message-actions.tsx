"use client";

import { useState } from "react";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@workspace/ui/components/alert-dialog";
import { Button } from "@workspace/ui/components/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@workspace/ui/components/dropdown-menu";
import { BookmarkIcon, CheckIcon, EyeIcon, HeartIcon, type IconProps, MoreHorizontalIcon, PenIcon, ThumbsUpIcon, Trash2Icon } from "@workspace/ui/components/icons";
import { type MessageAnswer, pinMessage, reactTo, removeMessage } from "../../lib/api-actions";
import { type Id, type Message, type Person, reactionNames, type ReactionName } from "../../lib/contract";
import { errorText } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

const reactions: Record<ReactionName, { label: string; icon: React.ComponentType<IconProps> }> = {
  agree: { label: "Agree", icon: ThumbsUpIcon }, love: { label: "Love it", icon: HeartIcon }, looking: { label: "Looking into it", icon: EyeIcon }, done: { label: "Done", icon: CheckIcon },
};

interface ActionProps { message: Message; onProblem: (problem: string | undefined) => void }

const hasReacted = ({ state }: Message, name: ReactionName, viewerId: Id | undefined) => state?.reactions.some((item) => item.name === name && item.personIds.includes(viewerId ?? "")) ?? false;

export function MessageActions({ message, author, onEdit, onChanged, onRemoved, onProblem }: ActionProps & {
  author: Person | undefined; onEdit: () => void; onChanged: (message: Message) => void; onRemoved: (id: Id) => void;
}) {
  const { session } = useWorkspace();
  const [removing, setRemoving] = useState(false);
  const own = session?.viewer.id === message.authorId;
  const pinned = message.state?.pinned ?? false;

  function run(work: Promise<MessageAnswer>) {
    onProblem(undefined);
    work.then((answer) => onChanged(answer.message), (reason: unknown) => onProblem(errorText(reason)));
  }
  function remove() {
    onProblem(undefined);
    removeMessage(message.id).then(() => onRemoved(message.id), (reason: unknown) => onProblem(errorText(reason)));
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" size="icon-xs" aria-label={`Actions for the message of ${author?.name ?? "an unknown person"}`} />}><MoreHorizontalIcon /></DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-44">
          {reactionNames.map((name) => {
            const { label, icon: Icon } = reactions[name];
            const on = hasReacted(message, name, session?.viewer.id);
            return <DropdownMenuItem key={name} onClick={() => run(reactTo(message.id, name, !on))}><Icon />{on ? `Undo "${label}"` : label}</DropdownMenuItem>;
          })}
          <DropdownMenuSeparator />
          <DropdownMenuItem onClick={() => run(pinMessage(message.id, !pinned))}><BookmarkIcon />{pinned ? "Unpin" : "Pin to channel"}</DropdownMenuItem>
          {own && <DropdownMenuItem onClick={onEdit}><PenIcon />Edit</DropdownMenuItem>}
          {(own || session?.isAdministrator) && <DropdownMenuItem variant="destructive" onClick={() => setRemoving(true)}><Trash2Icon />Remove</DropdownMenuItem>}
        </DropdownMenuContent>
      </DropdownMenu>
      <AlertDialog open={removing} onOpenChange={setRemoving}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Remove this message?</AlertDialogTitle>
            <AlertDialogDescription>It disappears for everybody, also from search and from the memory. This cannot be undone.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => { setRemoving(false); remove(); }}>Remove message</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

/** Shows the reactions to a message. Without `onChanged` they can only be read. */
export function Reactions({ message, onChanged, onProblem }: ActionProps & { onChanged?: (message: Message) => void }) {
  const { session, person } = useWorkspace();
  return (
    <div className="flex flex-wrap gap-1">
      {message.state!.reactions.map(({ name, personIds }) => {
        const { label, icon: Icon } = reactions[name];
        const on = hasReacted(message, name, session?.viewer.id);
        const people = personIds.map((id) => person(id)?.name ?? "Unknown person").join(", ");
        return (
          <Button key={name} size="xs" variant={on ? "secondary" : "outline"} aria-pressed={on} aria-label={`${label}: ${people}`} title={`${label}: ${people}`} disabled={!onChanged}
            onClick={() => { onProblem(undefined); reactTo(message.id, name, !on).then((answer) => onChanged?.(answer.message), (reason: unknown) => onProblem(errorText(reason))); }}>
            <Icon />{personIds.length}
          </Button>
        );
      })}
    </div>
  );
}
