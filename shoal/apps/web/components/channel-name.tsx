import { UserIcon } from "@workspace/ui/components/icons";
import type { Channel } from "../lib/contract";

export const channelLabel = (channel: Channel | undefined) => !channel ? "Unknown channel" : channel.kind === "dm" ? channel.name : `#${channel.name}`;

/** The design system has no hash or lock icon: channels get a typed "#" and the sidebar groups say which are private. */
export function ChannelMark({ kind }: { kind: Channel["kind"] }) {
  return kind === "dm"
    ? <UserIcon aria-hidden="true" className="size-4 shrink-0" />
    : <span aria-hidden="true" className="flex size-4 shrink-0 items-center justify-center text-muted-foreground">#</span>;
}
