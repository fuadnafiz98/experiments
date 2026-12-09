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

import { datasetTitle, type Job, type Source } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { Link } from "@/lib/router"

/* Datasets as badges: the ones the person can read are filled, the rest are outlined and struck through. */
export function DatasetBadges({
  readable,
  notReadable = [],
  className,
}: {
  readable: string[]
  notReadable?: string[]
  className?: string
}) {
  const { datasets } = useBrain()
  return (
    <div className={cn("flex flex-wrap gap-1.5", className)}>
      {readable.map((d) => (
        <Badge key={d} variant="secondary">
          <CircleCheckIcon data-icon="inline-start" className="text-success" />
          {datasetTitle(datasets, d)}
        </Badge>
      ))}
      {notReadable.map((d) => (
        <Tooltip key={d}>
          <TooltipTrigger render={<Badge variant="outline" className="text-faint line-through decoration-faint/60" />}>
            <CircleXIcon data-icon="inline-start" />
            {datasetTitle(datasets, d)}
          </TooltipTrigger>
          <TooltipContent>No read permission. cognee does not search this dataset.</TooltipContent>
        </Tooltip>
      ))}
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
              <TraceDescription>{job.log.length} lines</TraceDescription>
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
            Start it with <code>uv run uvicorn app.main:app --port 8000</code> in <code>company-brain/backend</code>.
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
        <Button render={<Link href="/" />}>Go to setup</Button>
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
    <div id={`source-${source.n}`} className="flex flex-col gap-1.5 rounded-lg bg-panel p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline" className="tabular-nums">
          {source.n}
        </Badge>
        <span className="font-medium">{datasetTitle(datasets, source.dataset)}</span>
        <span className="text-muted-foreground">·</span>
        {isTimeline ? (
          <span className="flex items-center gap-1 text-muted-foreground">
            <HistoryIcon className="size-3.5" /> Timeline fact
            {source.valid_at ? ` from ${source.valid_at.slice(0, 10)}` : ""}
            {source.invalid_at ? ` until ${source.invalid_at.slice(0, 10)}` : ""}
          </span>
        ) : (
          <button
            type="button"
            className="flex items-center gap-1 text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
            onClick={() => onOpen?.(source)}
          >
            <FileIcon className="size-3.5" />
            {source.document || "document"}
          </button>
        )}
      </div>
      <p className="line-clamp-4 text-muted-foreground">{source.text}</p>
    </div>
  )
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
