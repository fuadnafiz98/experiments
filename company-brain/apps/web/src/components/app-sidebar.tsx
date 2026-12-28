import * as React from "react"

import {
  BookOpenIcon,
  BotIcon,
  FolderIcon,
  HistoryIcon,
  HouseIcon,
  LayersIcon,
  SearchIcon,
  UsersIcon,
  FrameIcon,
  UserIcon,
} from "@workspace/ui/components/icons"
import { Logo } from "@workspace/ui/components/logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
} from "@workspace/ui/components/sidebar"

import { PersonSwitcher } from "@/components/person-switcher"
import { useBrain } from "@/lib/brain"
import { explore, manage } from "@/lib/nav"
import { Link, useLocation } from "@/lib/router"

const icons: Record<string, React.ReactNode> = {
  "/": <HouseIcon />,
  "/ask": <BotIcon />,
  "/experts": <UserIcon />,
  "/compare": <FrameIcon />,
  "/graph": <LayersIcon />,
  "/timeline": <HistoryIcon />,
  "/search": <SearchIcon />,
  "/sources": <FolderIcon />,
  "/ontology": <BookOpenIcon />,
  "/access": <UsersIcon />,
}

export function AppSidebar(props: React.ComponentProps<typeof Sidebar>) {
  const { pathname } = useLocation()
  const { status } = useBrain()
  return (
    <Sidebar variant="inset" {...props}>
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" render={<Link href="/" />}>
              <div className="flex aspect-square size-8 items-center justify-center rounded-lg bg-sidebar-primary text-sidebar-primary-foreground">
                <Logo className="size-5" />
              </div>
              <div className="grid flex-1 text-left leading-tight">
                <span className="truncate text-sm font-medium">Company brain</span>
                <span className="truncate text-xs text-muted-foreground" title={status?.tenant || undefined}>{status?.tenant || "Not set up yet"}</span>
              </div>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton isActive={pathname === "/"} render={<Link href="/" />}>
                {icons["/"]}
                <span>Home</span>
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarGroup>
        {[
          { title: "Explore", items: explore },
          { title: "Manage", items: manage },
        ].map((group) => (
          <SidebarGroup key={group.title}>
            <SidebarGroupLabel>{group.title}</SidebarGroupLabel>
            <SidebarMenu>
              {group.items.map((item) => (
                <SidebarMenuItem key={item.href}>
                  <SidebarMenuButton isActive={pathname === item.href} tooltip={item.title} render={<Link href={item.href} />}>
                    {icons[item.href]}
                    <span>{item.title}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroup>
        ))}
      </SidebarContent>
      <SidebarFooter>
        <PersonSwitcher />
      </SidebarFooter>
    </Sidebar>
  )
}
