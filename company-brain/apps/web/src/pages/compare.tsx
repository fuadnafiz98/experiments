import * as React from "react"

import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Field, FieldLabel } from "@workspace/ui/components/field"
import { ArrowRightIcon } from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { Spinner } from "@workspace/ui/components/spinner"

import { AgentReply, newTurn, useAgent, type Turn } from "@/components/agent-thread"
import { DatasetBadges, NeedsSetup, useReady } from "@/components/brain-ui"
import { DocumentSheet } from "@/components/document-sheet"
import { Page } from "@/components/site-header"
import { initials, count, type Source } from "@/lib/api"
import { useBrain } from "@/lib/brain"


export function ComparePage() {
  const ready = useReady()
  const { people, status, datasets, me } = useBrain()
  const [left, setLeft] = React.useState("")
  const [right, setRight] = React.useState("")
  const [question, setQuestion] = React.useState("")
  const [turns, setTurns] = React.useState<Record<"left" | "right", Turn | null>>({ left: null, right: null })
  const [open, setOpen] = React.useState<{ dataset: string; document: string } | null>(null)
  const run = useAgent()
  const busy = Object.values(turns).some((t) => t && !t.done)

  const choices = people.map((p) => ({ value: p.id, label: p.title ? `${p.name} · ${p.title}` : p.name }))
  const all = datasets.filter((d) => !d.memory_of).map((d) => d.name)

  // Start with the acting person (or whoever reads least) against whoever reads most, so the difference shows.
  React.useEffect(() => {
    const ids = people.map((p) => p.id)
    if (ids.length < 2 || (ids.includes(left) && ids.includes(right))) return
    const sorted = [...people].filter((p) => p.id !== "admin").sort((a, b) => a.readable.length - b.readable.length)
    const first = me && me.id !== "admin" && ids.includes(me.id) ? me.id : sorted[0].id
    setLeft(first)
    setRight([...sorted].reverse().find((p) => p.id !== first)?.id ?? sorted[0].id)
  }, [people, left, right, me])
  React.useEffect(() => {
    const first = status?.sample_questions[0]?.question
    if (first) setQuestion((q) => q || first)
  }, [status])

  const start = async () => {
    const q = question.trim()
    if (!q) return
    const sides = { left, right } as const
    const fresh = { left: newTurn(q, left), right: newTurn(q, right) }
    setTurns(fresh)
    // The local model answers one request at a time, so the two runs go one after the other.
    for (const side of ["left", "right"] as const) {
      await run(
        sides[side],
        q,
        [],
        null,
        (fn) => setTurns((t) => ({ ...t, [side]: t[side] ? fn(t[side]!) : t[side] })),
        () => {}
      )
    }
  }

  if (!ready) {
    return (
      <Page title="Compare access">
        <NeedsSetup />
      </Page>
    )
  }

  return (
    <Page
      wide
      title="Compare access"
      description="Ask one question as two people. The agent, the model and the graph are the same; only the permissions differ, so the answers do too."
    >
      <Card>
        <CardContent className="flex flex-col gap-4">
          <div className="grid gap-4 md:grid-cols-2">
            {(
              [
                ["First person", left, setLeft],
                ["Second person", right, setRight],
              ] as const
            ).map(([label, value, set]) => (
              <Field key={label} className="min-w-0">
                <FieldLabel>{label}</FieldLabel>
                <Select items={choices} value={value} onValueChange={(v) => v && set(v as string)}>
                  <SelectTrigger className="w-full min-w-0" title={choices.find((c) => c.value === value)?.label}>
                    <SelectValue className="min-w-0 truncate" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {choices.map((c) => (
                        <SelectItem key={c.value} value={c.value}>
                          {c.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
                <DatasetBadges
                  readable={people.find((p) => p.id === value)?.readable.filter((d) => all.includes(d)) ?? []}
                  notReadable={all.filter((d) => !people.find((p) => p.id === value)?.readable.includes(d))}
                />
              </Field>
            ))}
          </div>
          <form
            className="flex flex-col gap-2 sm:flex-row sm:items-end"
            onSubmit={(e) => {
              e.preventDefault()
              start()
            }}
          >
            <Field className="flex-1">
              <FieldLabel htmlFor="compare-question">Question</FieldLabel>
              <Input id="compare-question" value={question} onChange={(e) => setQuestion(e.target.value)} />
            </Field>
            <Button type="submit" disabled={busy || !question.trim()}>
              {busy ? <Spinner data-icon="inline-start" /> : <ArrowRightIcon data-icon="inline-start" />}
              Ask both
            </Button>
          </form>
          <div className="flex flex-wrap gap-1.5">
            {status?.sample_questions.map((s) => (
              <Button
                key={s.question}
                variant="ghost"
                size="xs"
                onClick={() => setQuestion(s.question)}
                className="h-auto max-w-full py-1 text-left whitespace-normal text-muted-foreground"
              >
                {s.question}
              </Button>
            ))}
          </div>
        </CardContent>
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        {(["left", "right"] as const).map((side) => {
          const turn = turns[side]
          const person = people.find((p) => p.id === (side === "left" ? left : right))
          return (
            <Card key={side} className="min-w-0">
              <CardHeader>
                <CardTitle className="flex items-center gap-2 [overflow-wrap:anywhere]">
                  <span
                    aria-hidden="true"
                    className="inline-flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold"
                    style={{ color: side === "left" ? "var(--dept-1)" : "var(--dept-2)", background: `color-mix(in oklab, ${side === "left" ? "var(--dept-1)" : "var(--dept-2)"} 14%, transparent)` }}
                  >
                    {person ? initials(person.name) : ""}
                  </span>
                  {person?.name}
                </CardTitle>
                <CardDescription className="[overflow-wrap:anywhere]">
                  {[person?.title, `reads ${person?.readable.filter((d) => all.includes(d)).length ?? 0} of ${count(all.length, "department")}`]
                    .filter(Boolean)
                    .join(" · ")}
                </CardDescription>
              </CardHeader>
              <CardContent>
                {turn ? (
                  turn.steps.length === 0 && !turn.done && side === "right" && turns.left && !turns.left.done ? (
                    <p className="text-sm text-muted-foreground">Waiting for the first answer. The local model runs one request at a time.</p>
                  ) : (
                    <AgentReply turn={turn} sessionId={null} compact onOpenSource={(s: Source) => s.document && setOpen({ dataset: s.dataset, document: s.document })} />
                  )
                ) : (
                  <p className="text-sm text-muted-foreground">The answer appears here.</p>
                )}
              </CardContent>
            </Card>
          )
        })}
      </div>
      <DocumentSheet target={open} onClose={() => setOpen(null)} />
    </Page>
  )
}
