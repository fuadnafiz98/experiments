import { Breadcrumb, BreadcrumbItem, BreadcrumbList, BreadcrumbPage } from "@workspace/ui/components/breadcrumb"
import { Badge } from "@workspace/ui/components/badge"
import { Separator } from "@workspace/ui/components/separator"
import { SidebarTrigger } from "@workspace/ui/components/sidebar"

import { ThemeToggle } from "@/components/theme-toggle"
import { useBrain } from "@/lib/brain"

/* The bar above every page: sidebar toggle, page name, model status and the theme switch. */
export function SiteHeader({ page }: { page: string }) {
  const { status } = useBrain()
  const ollama = status?.ollama
  return (
    <header className="flex h-11 shrink-0 items-center gap-2 border-b border-border/60 px-3">
      <SidebarTrigger className="-ml-0.5" />
      <Separator orientation="vertical" className="mr-1 data-vertical:h-4 data-vertical:self-auto" />
      <Breadcrumb>
        <BreadcrumbList>
          <BreadcrumbItem>
            <BreadcrumbPage>{page}</BreadcrumbPage>
          </BreadcrumbItem>
        </BreadcrumbList>
      </Breadcrumb>
      <div className="ml-auto flex items-center gap-2">
        {ollama && (
          <Badge variant={ollama.reachable && ollama.chat_model_ready ? "secondary" : "destructive"} className="max-sm:hidden">
            {ollama.reachable ? `Ollama · ${ollama.chat_model}` : "Ollama not reachable"}
          </Badge>
        )}
        <ThemeToggle />
      </div>
    </header>
  )
}

/* Page frame: header, then a scrolling column with the page title and its content. */
export function Page({
  title,
  description,
  actions,
  wide,
  children,
}: {
  title: string
  description?: React.ReactNode
  actions?: React.ReactNode
  wide?: boolean
  children: React.ReactNode
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page={title} />
      <div id="page" className="min-h-0 flex-1 overflow-y-auto">
        <div className={`mx-auto flex w-full flex-col gap-6 px-4 py-8 sm:px-8 ${wide ? "max-w-[1400px]" : "max-w-[1040px]"}`}>
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div className="flex max-w-2xl flex-col gap-1.5">
              <h1 className="text-2xl font-semibold tracking-tight text-title">{title}</h1>
              {description && <p className="text-base text-muted-foreground sm:text-sm">{description}</p>}
            </div>
            {actions && <div className="flex items-center gap-2">{actions}</div>}
          </div>
          {children}
        </div>
      </div>
    </div>
  )
}
