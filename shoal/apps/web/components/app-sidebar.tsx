"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BookmarkIcon, BotIcon, ChevronsUpDownIcon, LayersIcon, SearchIcon } from "@workspace/ui/components/icons";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuLabel, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu";
import { Kbd } from "@workspace/ui/components/kbd";
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader, SidebarMenu,
  SidebarMenuBadge, SidebarMenuButton, SidebarMenuItem, useSidebar,
} from "@workspace/ui/components/sidebar";
import { Skeleton } from "@workspace/ui/components/skeleton";
import type { Channel } from "../lib/contract";
import { ChannelMark } from "./channel-name";
import { channelHref, formatCompact, formatNumber } from "./format";
import { PersonAvatar } from "./person-avatar";
import { useWorkspace } from "./workspace-provider";

const pages = [
  { href: "/search", label: "Search", icon: SearchIcon },
  { href: "/memory", label: "Memory", icon: BookmarkIcon },
  { href: "/agent", label: "Agent", icon: BotIcon },
  { href: "/index-status", label: "Index", icon: LayersIcon },
];

const groups: { kind: Channel["kind"]; label: string }[] = [
  { kind: "public", label: "Channels" },
  { kind: "private", label: "Private channels" },
  { kind: "dm", label: "Direct messages" },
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
                {pages.map(({ href, label, icon: Icon }) => (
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
          {session && groups.map(({ kind, label }) => {
            const channels = session.channels.filter((channel) => channel.kind === kind);
            if (!channels.length) return null;
            return (
              <SidebarGroup key={kind}>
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
      <SidebarFooter><ViewerSwitcher /></SidebarFooter>
    </Sidebar>
  );
}

/** Browsing as someone else shows which channels, results and answers that person can reach. */
function ViewerSwitcher() {
  const { session, setViewer } = useWorkspace();
  if (!session) return <Skeleton className="h-12 w-full" />;
  const { viewer, people } = session;
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger render={<SidebarMenuButton size="lg" aria-label={`Viewing as ${viewer.name}. Change person`} />}>
            <PersonAvatar person={viewer} />
            <span className="flex min-w-0 flex-1 flex-col text-left">
              <span className="truncate">{viewer.name}</span>
              <span className="truncate text-xs text-muted-foreground">{viewer.title}</span>
            </span>
            <ChevronsUpDownIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" className="max-h-96">
            <DropdownMenuGroup>
              <DropdownMenuLabel>View as</DropdownMenuLabel>
              <DropdownMenuRadioGroup value={viewer.id} onValueChange={(value) => setViewer(String(value))}>
                {people.map((person) => (
                  <DropdownMenuRadioItem key={person.id} value={person.id} closeOnClick>
                    <PersonAvatar person={person} size="sm" />
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate">{person.name}</span>
                      <span className="truncate text-xs text-muted-foreground">{person.title}</span>
                    </span>
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
            </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  );
}
