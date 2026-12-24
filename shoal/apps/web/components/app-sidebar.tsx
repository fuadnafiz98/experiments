"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { BookmarkIcon, BotIcon, ChevronsUpDownIcon, LayersIcon, LogOutIcon, SearchIcon, Settings2Icon, Trash2Icon } from "@workspace/ui/components/icons";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu";
import { Kbd } from "@workspace/ui/components/kbd";
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader, SidebarMenu,
  SidebarMenuBadge, SidebarMenuButton, SidebarMenuItem, useSidebar,
} from "@workspace/ui/components/sidebar";
import { Skeleton } from "@workspace/ui/components/skeleton";
import { signOut } from "../lib/api";
import type { Channel } from "../lib/contract";
import { RemovalDialog } from "./admin/removal-dialog";
import { ChannelMark } from "./channel-name";
import { channelHref, formatCompact, formatNumber } from "./format";
import { PersonAvatar } from "./person-avatar";
import { errorText } from "./use-resource";
import { announceSessionChange, useWorkspace } from "./workspace-provider";

const pages = [
  { href: "/search", label: "Search", icon: SearchIcon, administratorsOnly: false },
  { href: "/memory", label: "Memory", icon: BookmarkIcon, administratorsOnly: false },
  { href: "/agent", label: "Agent", icon: BotIcon, administratorsOnly: false },
  { href: "/index-status", label: "Index", icon: LayersIcon, administratorsOnly: true },
  { href: "/admin", label: "Channels and data", icon: Settings2Icon, administratorsOnly: true },
];

const groups: { label: string; holds: (channel: Channel) => boolean }[] = [
  { label: "Channels", holds: ({ kind, archivedTs }) => kind === "public" && !archivedTs },
  { label: "Private channels", holds: ({ kind, archivedTs }) => kind === "private" && !archivedTs },
  { label: "Direct messages", holds: ({ kind }) => kind === "dm" },
  { label: "Archived channels", holds: ({ archivedTs }) => Boolean(archivedTs) },
];

export function AppSidebar({ onSearch }: { onSearch: () => void }) {
  const pathname = usePathname();
  const { session, error } = useWorkspace();
  const { setOpenMobile } = useSidebar();
  const close = () => setOpenMobile(false);

  return (
    <Sidebar variant="inset">
      <SidebarHeader>
        <div className="flex h-8 items-center px-2 text-base font-semibold text-title">Shoal</div>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton variant="outline" onClick={() => { close(); onSearch(); }}>
              <SearchIcon />
              <span className="flex-1">Quick search</span>
              <Kbd>Ctrl K</Kbd>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <nav aria-label="Workspace">
          <SidebarGroup>
            <SidebarGroupContent>
              <SidebarMenu>
                {pages.filter((page) => !page.administratorsOnly || session?.isAdministrator).map(({ href, label, icon: Icon }) => (
                  <SidebarMenuItem key={href}>
                    <SidebarMenuButton isActive={pathname === href} aria-current={pathname === href ? "page" : undefined} render={<Link href={href} onClick={close} />}>
                      <Icon /><span>{label}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        </nav>
        <nav aria-label="Channels">
          {!session && !error && (
            <SidebarGroup role="status" aria-label="Loading channels">
              {[0, 1, 2, 3, 4, 5].map((row) => <Skeleton key={row} className="my-1.5 h-5" />)}
            </SidebarGroup>
          )}
          {session && groups.map(({ label, holds }) => {
            const channels = session.channels.filter(holds);
            if (!channels.length) return null;
            return (
              <SidebarGroup key={label}>
                <SidebarGroupLabel>{label}</SidebarGroupLabel>
                <SidebarGroupContent>
                  <SidebarMenu>
                    {channels.map((channel) => {
                      const active = pathname === `/c/${encodeURIComponent(channel.id)}`;
                      return (
                        <SidebarMenuItem key={channel.id}>
                          <SidebarMenuButton isActive={active} aria-current={active ? "page" : undefined} className="pr-12" render={<Link href={channelHref(channel.id)} onClick={close} />}>
                            <ChannelMark kind={channel.kind} /><span>{channel.name}</span>
                          </SidebarMenuButton>
                          <SidebarMenuBadge className="text-muted-foreground">
                            <span aria-hidden="true">{formatCompact(channel.messageCount)}</span>
                            <span className="sr-only">{formatNumber(channel.messageCount)} messages</span>
                          </SidebarMenuBadge>
                        </SidebarMenuItem>
                      );
                    })}
                  </SidebarMenu>
                </SidebarGroupContent>
              </SidebarGroup>
            );
          })}
        </nav>
      </SidebarContent>
      <SidebarFooter><AccountMenu /></SidebarFooter>
    </Sidebar>
  );
}

function AccountMenu() {
  const { session } = useWorkspace();
  const [removing, setRemoving] = useState(false);
  const [problem, setProblem] = useState<string>();
  if (!session) return <Skeleton className="h-12 w-full" />;
  const { viewer } = session;

  async function leave() {
    try {
      await signOut();
      announceSessionChange();
      window.location.assign("/sign-in");
    } catch (reason) {
      setProblem(errorText(reason));
    }
  }

  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger render={<SidebarMenuButton size="lg" aria-label={`Signed in as ${viewer.name}. Account`} />}>
            <PersonAvatar person={viewer} />
            <span className="flex min-w-0 flex-1 flex-col text-left">
              <span className="truncate">{viewer.name}</span>
              <span className="truncate text-xs text-muted-foreground">{viewer.title}</span>
            </span>
            <ChevronsUpDownIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top">
            <DropdownMenuItem onClick={() => setRemoving(true)}><Trash2Icon />Delete my messages</DropdownMenuItem>
            <DropdownMenuItem onClick={() => void leave()}><LogOutIcon />Sign out</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        {removing && <RemovalDialog rule={{ kind: "person" }} title="Delete all your messages?" note="Everything you wrote goes, in all channels and direct messages, with the records of the memory that came from it. Documents that you shared stay, and so do copies in earlier backups."
          onClose={() => setRemoving(false)} onRemoved={() => window.location.reload()} />}
        {problem && <p role="alert" className="px-2 text-xs text-destructive">You are still signed in. {problem}</p>}
      </SidebarMenuItem>
    </SidebarMenu>
  );
}
