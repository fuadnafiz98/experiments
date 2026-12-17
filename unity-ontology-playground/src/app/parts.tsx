import type { ReactNode } from "react"
import { Badge } from "@workspace/ui/components/badge"
import { CodeBlock, CodeBlockContent, CodeBlockCopyButton, CodeBlockHeader, CodeBlockTitle, CodeBlockActions } from "@workspace/ui/components/code-block"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty"
import { EyeIcon, FileIcon, LinkIcon, TagIcon } from "@workspace/ui/components/icons"
import { visibleLinks } from "../engine/access.ts"
import type { Link, Page } from "../engine/types.ts"
import { usePlayground } from "./context.tsx"

export const TYPE_LABEL: Record<Page["pageType"], string> = { DEFAULT: "Page", CLASS: "Class", PROPERTY: "Property", RELATIONSHIP: "Relationship" }

export function TypeBadge({ type }: { type: Page["pageType"] }) {
  return <Badge variant={type === "DEFAULT" ? "outline" : "secondary"}>{TYPE_LABEL[type]}</Badge>
}

export function StateBadge({ state }: { state: Page["state"] }) {
  return state === "PUBLISHED" ? <Badge variant="default">Published</Badge> : <Badge variant="outline">Draft</Badge>
}

export function SectionTitle({ title, description, action }: { title: string; description?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0 max-w-3xl">
        <h2 className="text-lg font-semibold text-title">{title}</h2>
        {description && <p className="mt-1 text-base text-muted-foreground sm:text-sm">{description}</p>}
      </div>
      {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
    </div>
  )
}

export function Json({ value, title, height }: { value: unknown; title?: string; height?: string }) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2)
  return (
    <CodeBlock size="sm">
      {title && (
        <CodeBlockHeader>
          <CodeBlockTitle>{title}</CodeBlockTitle>
          <CodeBlockActions>
            <CodeBlockCopyButton value={text} />
          </CodeBlockActions>
        </CodeBlockHeader>
      )}
      <CodeBlockContent wrap style={height ? { maxHeight: height } : undefined}>
        {text}
      </CodeBlockContent>
    </CodeBlock>
  )
}

export function Nothing({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Empty className="rounded-xl bg-panel">
      <EmptyHeader>
        <EmptyTitle>{title}</EmptyTitle>
        {children && <EmptyDescription>{children}</EmptyDescription>}
      </EmptyHeader>
    </Empty>
  )
}

/** A page's or snippet's links, as the current persona sees them. */
export function Links({ links }: { links: Link[] }) {
  const { state, persona, go } = usePlayground()
  const { shown, hidden } = visibleLinks(persona, links, state)
  if (!links.length) return <p className="text-sm text-faint">No links.</p>
  return (
    <ul className="flex flex-col gap-1.5">
      {shown.map((l) => (
        <li key={l.type + l.id} className="flex min-w-0 items-center gap-2 text-sm">
          {l.type === "table" ? <TagIcon className="size-3.5 shrink-0 text-faint" /> : l.type === "url" ? <LinkIcon className="size-3.5 shrink-0 text-faint" /> : <FileIcon className="size-3.5 shrink-0 text-faint" />}
          {l.type === "url" ? (
            <a className="truncate underline-offset-4 hover:underline" href={l.id} target="_blank" rel="noreferrer">
              {l.id}
            </a>
          ) : l.type === "page" ? (
            <button className="truncate text-left underline-offset-4 hover:underline" onClick={() => go("pages", l.id)}>
              {state.pages.find((p) => p.id === l.id)?.title ?? l.id}
            </button>
          ) : (
            <button className="truncate text-left font-mono text-xs underline-offset-4 hover:underline" onClick={() => go("catalog", l.id)}>
              {l.id}
            </button>
          )}
          <span className="shrink-0 text-xs text-faint">{l.category === "SOURCE" ? "source" : ""}</span>
        </li>
      ))}
      {hidden.length > 0 && (
        <li className="flex items-center gap-2 text-sm text-faint">
          <EyeIcon className="size-3.5" />
          {hidden.length} link{hidden.length > 1 ? "s" : ""} hidden from {persona.name}
        </li>
      )}
    </ul>
  )
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="rounded-xl bg-panel p-4">
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="mt-1 text-2xl font-semibold tracking-tight text-title tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-faint">{hint}</div>}
    </div>
  )
}
