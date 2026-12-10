import { Avatar, AvatarFallback } from "@workspace/ui/components/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import { ChevronsUpDownIcon } from "@workspace/ui/components/icons"
import { SidebarMenu, SidebarMenuButton, SidebarMenuItem, useSidebar } from "@workspace/ui/components/sidebar"

import { count, initials, setActingPerson, useActingPerson } from "@/lib/api"
import { useBrain } from "@/lib/brain"

/* The NavUser composition from the design system, used to choose who the brain answers for. */
export function PersonSwitcher() {
  const { people, me } = useBrain()
  const person = useActingPerson()
  const { isMobile } = useSidebar()
  if (!people.length) return null
  const current = me ?? people[0]
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <DropdownMenu>
          <DropdownMenuTrigger render={<SidebarMenuButton size="lg" className="aria-expanded:bg-muted" />}>
            <Avatar>
              <AvatarFallback>{initials(current.name)}</AvatarFallback>
            </Avatar>
            <div className="grid flex-1 text-left text-sm leading-tight">
              <span className="truncate text-xs text-muted-foreground">Acting as</span>
              <span className="truncate font-medium" title={current.name}>{current.name}</span>
            </div>
            <ChevronsUpDownIcon className="ml-auto size-4" />
          </DropdownMenuTrigger>
          <DropdownMenuContent className="min-w-72 rounded-lg" side={isMobile ? "bottom" : "right"} align="end" sideOffset={4}>
            <DropdownMenuGroup>
              <DropdownMenuLabel>Answer as</DropdownMenuLabel>
            </DropdownMenuGroup>
            <DropdownMenuSeparator />
            <DropdownMenuRadioGroup value={person} onValueChange={(value) => setActingPerson(String(value))}>
              {people.map((p) => (
                <DropdownMenuRadioItem key={p.id} value={p.id}>
                  <div className="grid flex-1 leading-tight">
                    <span className="truncate" title={p.name}>{p.name}</span>
                    <span className="truncate text-xs text-muted-foreground">
                      {[p.title, count(p.readable.length, "dataset")].filter(Boolean).join(" · ")}
                    </span>
                  </div>
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}
