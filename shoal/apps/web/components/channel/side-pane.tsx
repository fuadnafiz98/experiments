"use client";

import { Button } from "@workspace/ui/components/button";
import { XIcon } from "@workspace/ui/components/icons";
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from "@workspace/ui/components/resizable";
import { Sheet, SheetContent, SheetTitle } from "@workspace/ui/components/sheet";
import { useIsMobile } from "@workspace/ui/hooks/use-mobile";

/**
 * Shows the main column with an optional pane on the right.
 * The pane is a resizable panel on wide screens and a sheet on narrow ones. The server cannot know the width, so styles hide the panel on
 * narrow screens until the sheet takes over.
 */
export function WithSidePane({ children, title, pane, onClose }: { children: React.ReactNode; title: string; pane: React.ReactNode; onClose: () => void }) {
  const isMobile = useIsMobile();
  return (
    <>
      <ResizablePanelGroup className="min-h-0 flex-1 max-md:[&>:not(:first-child)]:hidden!">
        <ResizablePanel id="main" minSize="40" className="flex min-h-0 flex-col">{children}</ResizablePanel>
        {pane && !isMobile && (
          <>
            <ResizableHandle />
            <ResizablePanel id="side" defaultSize="38" minSize="30">
              <aside aria-label={title} className="flex h-full min-h-0 flex-col">
                <div className="flex h-12 shrink-0 items-center justify-between border-b px-4">
                  <h2 className="truncate text-sm">{title}</h2>
                  <Button variant="ghost" size="icon-sm" aria-label={`Close ${title.toLowerCase()}`} onClick={onClose}><XIcon /></Button>
                </div>
                {pane}
              </aside>
            </ResizablePanel>
          </>
        )}
      </ResizablePanelGroup>
      {isMobile && (
        <Sheet open={Boolean(pane)} onOpenChange={(open) => { if (!open) onClose(); }}>
          <SheetContent className="gap-0 data-[side=right]:w-full">
            <div className="flex h-12 shrink-0 items-center border-b px-4"><SheetTitle className="text-sm">{title}</SheetTitle></div>
            {pane}
          </SheetContent>
        </Sheet>
      )}
    </>
  );
}
