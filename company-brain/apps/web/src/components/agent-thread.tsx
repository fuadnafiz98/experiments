import * as React from "react"

import { Bubble, BubbleContent } from "@workspace/ui/components/bubble"
import { Button } from "@workspace/ui/components/button"
import {
  BotIcon,
  CircleCheckIcon,
  CopyIcon,
  FileIcon,
  HistoryIcon,
  SearchIcon,
  StarIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Message, MessageAvatar, MessageContent, MessageFooter } from "@workspace/ui/components/message"
import { Spinner } from "@workspace/ui/components/spinner"
import { toast } from "@workspace/ui/components/toast"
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

import { CitedText, DatasetBadges, SourceCard, WithheldNotice } from "@/components/brain-ui"
import { api, ask, datasetTitle, type AgentEvent, type Source, type Withheld } from "@/lib/api"
import { useBrain } from "@/lib/brain"

export type Step = {
  id: string
  tool: string
  args: Record<string, unknown>
  status: "running" | "done"
  detail?: Record<string, unknown>
  sources?: Source[]
  preview?: string
}

export type Turn = {
  id: string
  question: string
  person: string
  readable: string[]
  notReadable: string[]
  steps: Step[]
  answer: string
  sources: Source[]
  withheld: Withheld[]
  done: boolean
  error?: string
  qaId?: string | null
  elapsedMs?: number
  rating?: number
}

export function newTurn(question: string, person: string): Turn {
  return {
    id: crypto.randomUUID(),
    question,
    person,
    readable: [],
    notReadable: [],
    steps: [],
    answer: "",
    sources: [],
    withheld: [],
    done: false,
  }
}

/* Applies one streamed agent event to a turn. */
export function reduceTurn(turn: Turn, event: AgentEvent): Turn {
  switch (event.type) {
    case "access":
      return { ...turn, readable: event.readable, notReadable: event.not_readable }
    case "step": {
      const steps = turn.steps.some((s) => s.id === event.id)
        ? turn.steps.map((s) => (s.id === event.id ? { ...s, ...event } : s))
        : [...turn.steps, { ...event }]
      return { ...turn, steps }
    }
    case "token":
      return { ...turn, answer: turn.answer + event.text }
    case "reset":
      return { ...turn, answer: "" }
    case "answer":
      return {
        ...turn,
        answer: event.text,
        sources: event.sources,
        withheld: event.withheld,
        qaId: event.qa_id,
        elapsedMs: event.elapsed_ms,
        done: true,
      }
    case "error":
      return { ...turn, error: event.message, done: true }
  }
}

/* Runs the agent for one question and keeps the turn up to date. */
export function useAgent() {
  const run = React.useCallback(
    async (
      person: string,
      question: string,
      history: { role: string; content: string }[],
      sessionId: string | null,
      update: (fn: (t: Turn) => Turn) => void,
      onSession: (id: string) => void
    ) => {
      await ask(person, question, history, sessionId, (event) => {
        if (event.type === "access") onSession(event.session_id)
        update((t) => reduceTurn(t, event))
      }).catch((error: Error) => update((t) => ({ ...t, error: error.message, done: true })))
    },
    []
  )
  return run
}

const toolLabels: Record<string, string> = {
  search_knowledge: "Searched the knowledge graph",
  search_timeline: "Searched the timeline",
  read_document: "Read a document",
}

const toolIcons: Record<string, React.ReactNode> = {
  search_knowledge: <SearchIcon />,
  search_timeline: <HistoryIcon />,
  read_document: <FileIcon />,
}

function stepDescription(step: Step, datasets: ReturnType<typeof useBrain>["datasets"]) {
  const d = step.detail ?? {}
  const parts: string[] = []
  if (Array.isArray(d.datasets)) parts.push(`${d.datasets.length} datasets`)
  if (typeof d.passages === "number") parts.push(`${d.passages} passages`)
  if (typeof d.graph_blocks === "number") parts.push(`${d.graph_blocks} graph contexts`)
  if (typeof d.facts === "number") parts.push(`${d.facts} facts`)
  if (typeof d.document === "string") parts.push(`${datasetTitle(datasets, String(d.dataset))} / ${d.document}`)
  if (typeof d.elapsed_ms === "number") parts.push(`${(Number(d.elapsed_ms) / 1000).toFixed(1)}s`)
  return parts.join(" · ")
}

export function AssistantAvatar() {
  return (
    <MessageAvatar className="size-8 text-muted-foreground">
      <BotIcon className="size-4" aria-hidden="true" />
    </MessageAvatar>
  )
}

/* The agent's reply: access scope, tool steps, the cited answer, sources and feedback. */
export function AgentReply({
  turn,
  sessionId,
  onOpenSource,
  compact,
  onRate,
}: {
  turn: Turn
  sessionId: string | null
  onOpenSource: (s: Source) => void
  compact?: boolean
  onRate?: (rating: number) => void
}) {
  const { datasets } = useBrain()
  const thinking = !turn.done && !turn.answer
  return (
    <Message>
      <AssistantAvatar />
      <MessageContent className="w-full max-w-none gap-3">
        {(turn.readable.length > 0 || turn.notReadable.length > 0) && (
          <div className="flex flex-col gap-1.5">
            <span className="text-xs text-muted-foreground">Searching as this person can read</span>
            <DatasetBadges readable={turn.readable} notReadable={turn.notReadable} />
          </div>
        )}
        <Trace>
          {turn.steps.map((step) => (
            <TraceCollapsible key={step.id}>
              <TraceCollapsibleTrigger>
                <TraceLine status={step.status === "running" ? "running" : undefined}>
                  <TraceIcon>{step.status === "running" ? <Spinner /> : toolIcons[step.tool] ?? <CircleCheckIcon />}</TraceIcon>
                  <TraceTitle>
                    {toolLabels[step.tool] ?? step.tool}
                    {typeof step.args.query === "string" && step.args.query ? `: “${step.args.query}”` : ""}
                  </TraceTitle>
                  <TraceDescription>{stepDescription(step, datasets)}</TraceDescription>
                </TraceLine>
              </TraceCollapsibleTrigger>
              <TraceCollapsibleContent>
                <pre className="max-h-64 overflow-y-auto font-mono text-xs/5 whitespace-pre-wrap">{step.preview}</pre>
              </TraceCollapsibleContent>
            </TraceCollapsible>
          ))}
          {thinking && turn.steps.every((s) => s.status === "done") && (
            <TraceLine status="running">
              <TraceIcon>
                <Spinner />
              </TraceIcon>
              <TraceTitle>{turn.steps.length ? "Writing the answer" : "Checking permissions"}</TraceTitle>
            </TraceLine>
          )}
          {turn.error && (
            <TraceLine status="error">
              <TraceIcon>
                <TriangleAlertIcon />
              </TraceIcon>
              <TraceTitle>{turn.error}</TraceTitle>
            </TraceLine>
          )}
        </Trace>
        {turn.answer && (
          <Bubble variant="ghost">
            <BubbleContent className="text-base/7 sm:text-sm/6">
              <CitedText text={turn.answer} sources={turn.sources} />
            </BubbleContent>
          </Bubble>
        )}
        {turn.done && <WithheldNotice items={turn.withheld} />}
        {turn.done && turn.sources.length > 0 && <SourceList turn={turn} compact={compact} onOpenSource={onOpenSource} />}
        {turn.done && !turn.error && (
          <MessageFooter className="gap-0.5">
            <Button
              variant="ghost"
              size="icon-xs"
              aria-label="Copy answer"
              onClick={() => {
                navigator.clipboard.writeText(turn.answer)
                toast.add({ title: "Answer copied" })
              }}
            >
              <CopyIcon />
            </Button>
            {turn.qaId && sessionId && (
              <Rating turn={turn} sessionId={sessionId} onRate={onRate} />
            )}
            {turn.elapsedMs !== undefined && (
              <span className="ml-2 text-xs text-faint">{(turn.elapsedMs / 1000).toFixed(1)}s</span>
            )}
          </MessageFooter>
        )}
      </MessageContent>
    </Message>
  )
}

/* The sources the answer cites, with the rest of what the agent read one click away. */
function SourceList({ turn, compact, onOpenSource }: { turn: Turn; compact?: boolean; onOpenSource: (s: Source) => void }) {
  const [all, setAll] = React.useState(false)
  const cited = turn.sources.filter((s) => turn.answer.includes(`[${s.n}]`))
  const shown = all || cited.length === 0 ? turn.sources : cited
  const departments = new Set(turn.sources.map((s) => s.dataset)).size
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>
          Cites {cited.length} of {turn.sources.length} sources read from {departments} {departments === 1 ? "department" : "departments"}
        </span>
        {cited.length > 0 && cited.length < turn.sources.length && (
          <Button variant="ghost" size="xs" onClick={() => setAll((a) => !a)}>
            {all ? "Show cited only" : "Show all"}
          </Button>
        )}
      </div>
      <div className={compact ? "flex flex-col gap-2" : "grid gap-2 md:grid-cols-2"}>
        {shown.map((s) => (
          <SourceCard key={s.n} source={s} onOpen={onOpenSource} />
        ))}
      </div>
    </div>
  )
}

/* 1 to 5 stars, stored as cognee session feedback on this answer. */
function Rating({ turn, sessionId, onRate }: { turn: Turn; sessionId: string; onRate?: (r: number) => void }) {
  const [hover, setHover] = React.useState(0)
  const rate = async (score: number) => {
    try {
      await api("/api/feedback", { method: "POST", json: { session_id: sessionId, qa_id: turn.qaId, score }, person: turn.person })
      onRate?.(score)
      toast.add({ title: `Rated ${score} of 5`, description: "Saved as cognee session feedback. Consolidate memory to apply it to the graph." })
    } catch (error) {
      toast.add({ title: "Could not save the rating", description: (error as Error).message, type: "error" })
    }
  }
  const value = hover || turn.rating || 0
  return (
    <div className="flex items-center" onPointerLeave={() => setHover(0)}>
      {[1, 2, 3, 4, 5].map((n) => (
        <Tooltip key={n}>
          <TooltipTrigger
            render={
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Rate ${n} of 5`}
                onPointerEnter={() => setHover(n)}
                onClick={() => rate(n)}
                className={n <= value ? "text-warning" : "text-faint"}
              />
            }
          >
            <StarIcon />
          </TooltipTrigger>
          <TooltipContent>Rate {n} of 5</TooltipContent>
        </Tooltip>
      ))}
    </div>
  )
}

export function UserMessage({ text }: { text: string }) {
  return (
    <Message align="end">
      <MessageContent>
        <Bubble>
          <BubbleContent>{text}</BubbleContent>
        </Bubble>
      </MessageContent>
    </Message>
  )
}
