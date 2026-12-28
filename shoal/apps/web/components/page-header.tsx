"use client";

import { Separator } from "@workspace/ui/components/separator";
import { SidebarTrigger } from "@workspace/ui/components/sidebar";

export function PageHeader({ title, description, children }: { title: React.ReactNode; description?: string; children?: React.ReactNode }) {
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b px-3 sm:px-4">
      <SidebarTrigger aria-label="Toggle sidebar" />
      <Separator orientation="vertical" className="data-vertical:h-4 data-vertical:self-center" />
      <h1 className="flex min-w-0 shrink-0 items-center gap-1.5 truncate text-sm [&_svg]:size-4 [&_svg]:shrink-0">{title}</h1>
      {description && <p className="hidden min-w-0 truncate text-sm text-muted-foreground md:block">{description}</p>}
      <div className="ml-auto flex shrink-0 items-center gap-1">{children}</div>
    </header>
  );
}
