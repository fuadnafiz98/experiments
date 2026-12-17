import { useState } from "react"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Trace, TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger, TraceDescription, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace"
import { ArrowRightIcon, BotIcon, CircleAlertIcon, CircleCheckIcon, PenIcon } from "@workspace/ui/components/icons"
import { canReadTable } from "../../engine/access.ts"
import { handle, request } from "../../engine/mcp.ts"
import { usePlayground } from "../context.tsx"
import { Json, SectionTitle } from "../parts.tsx"

interface Done {
  tool: string
  args: Record<string, unknown>
  thought: string
  result: unknown
  isError: boolean
  as: string
}

function summary(tool: string, result: unknown, isError: boolean): string {
  const r = result as Record<string, unknown>
  if (isError) return String(r?.message ?? r?.error ?? "error")
  if (tool === "ontology_search") {
    const hits = (r.results as { kind: string; title: string; state?: string }[]) ?? []
    return hits.length ? hits.map((h) => `${h.title} (${h.kind}${h.state === "DRAFT" ? ", draft" : ""})`).join(", ") : "No results"
  }
  if (tool === "ontology_get_asset_info") return r.display_name ? `${r.display_name}: ${r.state}, ${((r.links as unknown[]) ?? []).length} visible links` : r.columns ? `${(r.columns as unknown[]).length} columns` : "Read"
  if (tool === "ontology_list_domains") return `${((r.domains as unknown[]) ?? []).length} domains`
  if (tool === "ontology_create_page") return `Saved ${r.display_name} as ${r.state}`
  return "Accepted"
}

export function AgentView() {
  const { state, persona, update, go } = usePlayground()
  const [scenarioId, setScenarioId] = useState(state.world.scenarios[0].id)
  const scenario = state.world.scenarios.find((s) => s.id === scenarioId)!
  const [done, setDone] = useState<Done[]>([])
  const [draftResult, setDraftResult] = useState<Done>()
  const finished = done.length === scenario.steps.length
  const tables = Object.fromEntries(state.tables.map((t) => [t.fullName, t.rows]))
  const blocked = scenario.governed.needs.filter((t) => !canReadTable(persona, t, state))

  function step() {
    const next = scenario.steps[done.length]
    if (!next) return
    const out = handle(state, persona, request("tools/call", { name: next.tool, arguments: next.arguments }))
    update(() => out.state)
    setDone((d) => [...d, { tool: next.tool, args: next.arguments, thought: next.thought, result: out.result ?? out.response, isError: !!out.isError || "error" in out.response, as: persona.name }])
  }
  function runAll() {
    let s = state
    const out: Done[] = [...done]
    for (const next of scenario.steps.slice(done.length)) {
      const r = handle(s, persona, request("tools/call", { name: next.tool, arguments: next.arguments }))
      s = r.state
      out.push({ tool: next.tool, args: next.arguments, thought: next.thought, result: r.result ?? r.response, isError: !!r.isError || "error" in r.response, as: persona.name })
    }
    update(() => s)
    setDone(out)
  }
  function pick(id: string) {
    setScenarioId(id)
    setDone([])
    setDraftResult(undefined)
  }
  function saveDraft() {
    if (!scenario.draft) return
    const out = handle(state, persona, request("tools/call", { name: "ontology_create_page", arguments: scenario.draft }))
    update(() => out.state)
    setDraftResult({ tool: "ontology_create_page", args: scenario.draft, thought: "", result: out.result ?? out.response, isError: !!out.isError || "error" in out.response, as: persona.name })
  }

  return (
    <div className="flex flex-col gap-8">
      <SectionTitle
        title="Agent run"
        description={`An agent answers a business question through the MCP tools, the way the upstream walkthrough describes. Each call runs against this world as ${persona.name}, so switching who you act as, unpublishing a page or changing a sync changes what the agent finds.`}
      />
      <div className="flex flex-wrap gap-2">
        {state.world.scenarios.map((s) => (
          <Button key={s.id} variant={s.id === scenario.id ? "default" : "secondary"} onClick={() => pick(s.id)}>
            {s.question}
          </Button>
        ))}
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_1fr]">
        <section className="flex flex-col gap-4">
          <div className="rounded-xl bg-panel p-4">
            <div className="text-xs text-faint">The user asks</div>
            <p className="mt-1 text-lg font-semibold text-title">{scenario.question}</p>
          </div>
          <Trace>
            {scenario.steps.map((s, i) => {
              const d = done[i]
              if (!d)
                return (
                  <TraceLine key={i} status={i === done.length ? undefined : "pending"}>
                    <TraceIcon>
                      <BotIcon />
                    </TraceIcon>
                    <TraceTitle>{s.tool}</TraceTitle>
                    <TraceDescription>{i === done.length ? "next" : ""}</TraceDescription>
                  </TraceLine>
                )
              return (
                <TraceCollapsible key={i}>
                  <TraceCollapsibleTrigger>
                    <TraceLine status={d.isError ? "error" : undefined}>
                      <TraceIcon>{d.isError ? <CircleAlertIcon /> : <CircleCheckIcon />}</TraceIcon>
                      <TraceTitle>
                        {d.tool} <span className="text-faint">{JSON.stringify(d.args.search_query ?? d.args.asset_id ?? "")}</span>
                      </TraceTitle>
                    </TraceLine>
                  </TraceCollapsibleTrigger>
                  <div className="ml-6 text-sm text-muted-foreground">
                    <p className="italic">{d.thought}</p>
                    <p className="mt-0.5 text-foreground">{summary(d.tool, d.result, d.isError)}</p>
                  </div>
                  <TraceCollapsibleContent>
                    <div className="flex flex-col gap-2">
                      <Json value={{ name: d.tool, arguments: d.args }} title="Request" />
                      <Json value={d.result} title={`Result as ${d.as}`} height="320px" />
                    </div>
                  </TraceCollapsibleContent>
                </TraceCollapsible>
              )
            })}
          </Trace>
          <div className="flex flex-wrap gap-2">
            <Button onClick={step} disabled={finished}>
              <ArrowRightIcon />
              Next tool call
            </Button>
            <Button variant="secondary" onClick={runAll} disabled={finished}>
              Run all
            </Button>
            <Button variant="ghost" onClick={() => (setDone([]), setDraftResult(undefined))}>
              Start over
            </Button>
          </div>
        </section>

        <section className="flex flex-col gap-4">
          <div className="rounded-xl bg-panel p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold text-title">Without the ontology</h3>
              <Badge variant="outline">guess</Badge>
            </div>
            <p className="mt-1 text-sm text-muted-foreground">{scenario.naive.explanation}</p>
            <div className="mt-3">
              <Json value={scenario.naive.sql} />
            </div>
            <p className="mt-3 text-2xl font-semibold tracking-tight text-title tabular-nums">{scenario.format(scenario.naive.compute(tables))}</p>
          </div>
          <div className={`rounded-xl p-4 ${finished ? "bg-chip" : "bg-panel"}`}>
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold text-title">With the ontology</h3>
              <Badge variant={finished ? "default" : "outline"}>{finished ? "governed" : `after ${scenario.steps.length - done.length} more calls`}</Badge>
            </div>
            {finished ? (
              <>
                <p className="mt-1 text-sm text-muted-foreground">{scenario.governed.explanation}</p>
                <div className="mt-3">
                  <Json value={scenario.governed.sql} />
                </div>
                {blocked.length ? (
                  <Alert className="mt-3" variant="destructive">
                    <CircleAlertIcon />
                    <AlertTitle>The agent's SQL tool would be refused</AlertTitle>
                    <AlertDescription>
                      {persona.name} cannot read {blocked.join(", ")}. The ontology still told the agent the rule; running it needs a grant. Switch to someone with access to see the number.
                    </AlertDescription>
                  </Alert>
                ) : (
                  <p className="mt-3 text-2xl font-semibold tracking-tight text-title tabular-nums">{scenario.format(scenario.governed.compute(tables))}</p>
                )}
                <p className="mt-2 text-xs text-faint">Both numbers are computed in your browser from the world's sample rows ({state.tables.reduce((a, t) => a + t.rows.length, 0).toLocaleString()} rows). See the Catalog tab.</p>
              </>
            ) : (
              <p className="mt-1 text-sm text-muted-foreground">Step through the tool calls to let the agent find the rule.</p>
            )}
          </div>
          {finished && scenario.draft && (
            <div className="rounded-xl bg-panel p-4">
              <h3 className="font-semibold text-title">The user adds a rule</h3>
              <p className="mt-1 text-sm text-muted-foreground">“{scenario.draft.content}”</p>
              <p className="mt-2 text-sm text-muted-foreground">The agent saves it with ontology_create_page. It runs as {persona.name} and can only make a draft; a curator decides whether to publish.</p>
              <div className="mt-3 flex flex-wrap gap-2">
                <Button onClick={saveDraft} disabled={!!draftResult && !draftResult.isError}>
                  <PenIcon />
                  Save as a draft page
                </Button>
                {draftResult && !draftResult.isError && (
                  <Button variant="secondary" onClick={() => go("pages", (draftResult.result as { name: string }).name)}>
                    Review the draft
                  </Button>
                )}
              </div>
              {draftResult && (
                <div className="mt-3">
                  <Json value={draftResult.result} title="ontology_create_page result" />
                </div>
              )}
            </div>
          )}
          {state.feedback.length > 0 && (
            <div>
              <h3 className="mb-1 text-sm font-semibold text-title">Feedback the server logged ({state.feedback.length})</h3>
              <p className="mb-2 text-xs text-faint">The server writes feedback to its log and stores nothing.</p>
              <Json value={state.feedback[0]} height="200px" />
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
