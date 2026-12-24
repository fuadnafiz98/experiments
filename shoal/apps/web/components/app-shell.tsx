"use client";

import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { SidebarInset, SidebarProvider } from "@workspace/ui/components/sidebar";
import { AppSidebar } from "./app-sidebar";
import { SearchPalette } from "./search/search-palette";
import { WorkspaceProvider } from "./workspace-provider";

export function AppShell({ children }: { children: React.ReactNode }) {
  return usePathname() === "/sign-in" ? children : <SignedInShell>{children}</SignedInShell>;
}

function SignedInShell({ children }: { children: React.ReactNode }) {
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key.toLowerCase() !== "k" || !(event.metaKey || event.ctrlKey)) return;
      event.preventDefault();
      setSearching((open) => !open);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <WorkspaceProvider>
      <SidebarProvider className="h-svh min-h-0">
        <AppSidebar onSearch={() => setSearching(true)} />
        <SidebarInset className="min-h-0 overflow-hidden">{children}</SidebarInset>
        <SearchPalette open={searching} onOpenChange={setSearching} />
      </SidebarProvider>
    </WorkspaceProvider>
  );
}
