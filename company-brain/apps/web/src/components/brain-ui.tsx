import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@workspace/ui/components/empty"
import {
  CircleCheckIcon,
  CircleXIcon,
  EyeIcon,
  FileIcon,
  HistoryIcon,
  LayersIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Spinner } from "@workspace/ui/components/spinner"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@workspace/ui/components/trace"
import { cn } from "@workspace/ui/lib/utils"

import { count, datasetTitle, type Job, type Source } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { Link } from "@/lib/router"

/*
  Datasets as badges: the ones the person can read are filled, the rest are outlined and struck through.
  Long titles truncate inside the badge and keep the full title on hover. With collapseNotReadable,
  the unreadable ones become one "N not searched" badge, for narrow columns.
*/
export function DatasetBadges({
  readable,
  notReadable = [],
  collapseNotReadable,
  className,
}: {
  readable: string[]
  notReadable?: string[]
  collapseNotReadable?: boolean
  className?: string
}) {
  const { datasets } = useBrain()
  const hidden = notReadable.map((d) => datasetTitle(datasets, d))
  return (
    <div className={cn("flex min-w-0 flex-wrap gap-1.5", className)}>
      {readable.map((d) => (
        <Badge key={d} variant="secondary" className="max-w-full" title={datasetTitle(datasets, d)}>
          <CircleCheckIcon data-icon="inline-start" className="shrink-0 text-success" />
          <span className="truncate">{datasetTitle(datasets, d)}</span>
        </Badge>
      ))}
      {collapseNotReadable && hidden.length > 0 ? (
        <Tooltip>
          <TooltipTrigger render={<Badge variant="outline" className="text-faint" />}>
            <CircleXIcon data-icon="inline-start" />
            {count(hidden.length, "department")} not searched
          </TooltipTrigger>
          <TooltipContent className="max-w-80">No read permission: {hidden.join(", ")}</TooltipContent>
        </Tooltip>
      ) : (
        notReadable.map((d, i) => (
          <Tooltip key={d}>
            <TooltipTrigger render={<Badge variant="outline" className="max-w-full text-faint line-through decoration-faint/60" />}>
              <CircleXIcon data-icon="inline-start" className="shrink-0" />
              <span className="truncate">{hidden[i]}</span>
            </TooltipTrigger>
            <TooltipContent className="max-w-80">{hidden[i]}: no read permission. cognee does not search this dataset.</TooltipContent>
          </Tooltip>
        ))
      )}
    </div>
  )
}

const stepIcon = (status: string) =>
  status === "running" ? (
    <Spinner />
  ) : status === "failed" ? (
    <TriangleAlertIcon />
  ) : status === "done" ? (
    <CircleCheckIcon />
  ) : (
    <LayersIcon />
  )

/* A background job's steps as a trace, with its log under a collapsible line. */
export function JobProgress({ job }: { job: Job }) {
  const traceStatus = (s: string) => (s === "running" ? "running" : s === "failed" ? "error" : s === "pending" ? "pending" : undefined)
  return (
    <Trace>
      {job.steps.map((step) => (
        <TraceLine key={step.key} status={traceStatus(step.status)}>
          <TraceIcon>{stepIcon(step.status)}</TraceIcon>
          <TraceTitle>{step.label}</TraceTitle>
          <TraceDescription>
            {step.status === "skipped" ? "Skipped" : step.detail}
            {step.started && step.finished ? ` · ${Math.max(1, Math.round(step.finished - step.started))}s` : ""}
          </TraceDescription>
        </TraceLine>
      ))}
      {job.log.length > 0 && (
        <TraceCollapsible defaultOpen={job.status === "failed"}>
          <TraceCollapsibleTrigger>
            <TraceLine status={job.status === "failed" ? "error" : undefined}>
              <TraceIcon>
                <HistoryIcon />
              </TraceIcon>
              <TraceTitle>{job.status === "failed" ? "Job failed. Show the log" : "Show the log"}</TraceTitle>
              <TraceDescription>{count(job.log.length, "line")}</TraceDescription>
            </TraceLine>
          </TraceCollapsibleTrigger>
          <TraceCollapsibleContent>
            <div className="max-h-64 overflow-y-auto">
              {job.log.slice(-120).map((line, i) => (
                <p key={i} className="font-mono text-xs/5 break-all whitespace-pre-wrap">
                  {line}
                </p>
              ))}
            </div>
          </TraceCollapsibleContent>
        </TraceCollapsible>
      )}
    </Trace>
  )
}

/* Shown on pages that need the sample company loaded first. */
export function NeedsSetup() {
  const { status } = useBrain()
  if (status === undefined) {
    return (
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <TriangleAlertIcon />
          </EmptyMedia>
          <EmptyTitle>The backend is not running</EmptyTitle>
          <EmptyDescription>
            Start it in <code className="whitespace-nowrap">company-brain/backend</code> with{" "}
            <code className="[overflow-wrap:anywhere]">uv run uvicorn app.main:app --port 8000</code>, then reload this page.
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    )
  }
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <LayersIcon />
        </EmptyMedia>
        <EmptyTitle>Nothing loaded yet</EmptyTitle>
        <EmptyDescription>Load the sample company from the home page to build the brain.</EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button nativeButton={false} render={<Link href="/" />}>Go to setup</Button>
      </EmptyContent>
    </Empty>
  )
}

export function useReady() {
  const { status } = useBrain()
  return !!status?.ready && status.ingested
}

/* One cited source: number, where it came from, and the passage. */
export function SourceCard({ source, onOpen }: { source: Source; onOpen?: (s: Source) => void }) {
  const { datasets } = useBrain()
  const isTimeline = source.kind === "timeline"
  return (
    <div id={`source-${source.n}`} className="flex min-w-0 flex-col gap-1.5 rounded-lg bg-panel p-3 text-sm ring-1 ring-foreground/10">
      <div className="flex min-w-0 items-center gap-2">
        <Badge variant="outline" className="tabular-nums">
          {source.n}
        </Badge>
        <span className="min-w-0 truncate font-medium" title={datasetTitle(datasets, source.dataset)}>
          {datasetTitle(datasets, source.dataset)}
        </span>
      </div>
      {isTimeline ? (
        <span className="flex items-center gap-1.5 text-muted-foreground">
          <HistoryIcon className="size-3.5 shrink-0" /> Timeline fact
          {source.valid_at ? ` from ${source.valid_at.slice(0, 10)}` : ""}
          {source.invalid_at ? ` until ${source.invalid_at.slice(0, 10)}` : ""}
        </span>
      ) : (
        <button
          type="button"
          title={source.document || undefined}
          className="flex min-w-0 items-start gap-1.5 text-left text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
          onClick={() => onOpen?.(source)}
        >
          <FileIcon className="mt-0.5 size-3.5 shrink-0" />
          <span className="line-clamp-2 [overflow-wrap:anywhere]">{source.document || "Document"}</span>
        </button>
      )}
      <p className="line-clamp-4 text-muted-foreground [overflow-wrap:anywhere]">{plainExcerpt(source.text)}</p>
    </div>
  )
}

/* Passages are raw document text; drop Markdown heading and emphasis marks so the preview reads as prose. */
function plainExcerpt(text: string) {
  return text
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\*\*|__/g, "")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim()
}

/* Renders answer text with [n] citations as links to the source cards. */
export function CitedText({ text, sources }: { text: string; sources: Source[] }) {
  const parts = text.split(/(\[\d+\])/g)
  const known = new Set(sources.map((s) => s.n))
  return (
    <>
      {parts.map((part, i) => {
        const m = part.match(/^\[(\d+)\]$/)
        if (m && known.has(Number(m[1]))) {
          return (
            <a
              key={i}
              href={`#source-${m[1]}`}
              onClick={(e) => {
                e.preventDefault()
                document.getElementById(`source-${m[1]}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" })
              }}
              className="mx-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-chip px-1 align-text-top text-[11px] tabular-nums text-muted-foreground no-underline hover:bg-chip-hover hover:text-foreground"
            >
              {m[1]}
            </a>
          )
        }
        return <React.Fragment key={i}>{part}</React.Fragment>
      })}
    </>
  )
}

export function WithheldNotice({ items }: { items: { dataset: string; title: string }[] }) {
  if (!items.length) return null
  return (
    <div className="flex items-start gap-2 rounded-lg bg-warning-muted p-3 text-sm">
      <EyeIcon className="mt-0.5 size-4 shrink-0 text-warning" />
      <div className="flex flex-col gap-1">
        <span className="font-medium">Part of the answer may be in departments you cannot read</span>
        <span className="text-muted-foreground">
          {items.map((w) => w.title).join(", ")} look relevant, but the brain did not search them for you. Ask the dataset
          owner for access. Only the department names are shown, never their content.
        </span>
      </div>
    </div>
  )
}
