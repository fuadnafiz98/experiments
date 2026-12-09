import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { ArrowUpIcon, RefreshIcon, SparklesIcon } from "@workspace/ui/components/icons"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupButton,
  InputGroupText,
  InputGroupTextarea,
} from "@workspace/ui/components/input-group"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@workspace/ui/components/message-scroller"
import { Spinner } from "@workspace/ui/components/spinner"
import { toast } from "@workspace/ui/components/toast"

import { AgentReply, UserMessage, newTurn, useAgent, type Turn } from "@/components/agent-thread"
import { DatasetBadges, NeedsSetup, useReady } from "@/components/brain-ui"
import { DocumentSheet } from "@/components/document-sheet"
import { SiteHeader } from "@/components/site-header"
import { api, useActingPerson, type Source } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { useSearchParam } from "@/lib/router"

export function AskPage() {
  const ready = useReady()
  const person = useActingPerson()
  const { me, status, datasets } = useBrain()
  const prefill = useSearchParam("q")
  const [draft, setDraft] = React.useState(prefill ?? "")
  const [turns, setTurns] = React.useState<Turn[]>([])
  const [sessionId, setSessionId] = React.useState<string | null>(null)
  const [open, setOpen] = React.useState<{ dataset: string; document: string } | null>(null)
  const [improving, setImproving] = React.useState(false)
  const run = useAgent()
  const busy = turns.some((t) => !t.done)

  React.useEffect(() => {
    if (prefill) setDraft(prefill)
  }, [prefill])

  // A new person starts a new conversation: their memory and permissions are different.
  React.useEffect(() => {
    setTurns([])
    setSessionId(null)
  }, [person])

  const send = (question: string) => {
    const q = question.trim()
    if (!q || busy) return
    const turn = newTurn(q, person)
    const history = turns
      .filter((t) => t.done && !t.error)
      .flatMap((t) => [
        { role: "user", content: t.question },
        { role: "assistant", content: t.answer },
      ])
    setTurns((all) => [...all, turn])
    setDraft("")
    const update = (fn: (t: Turn) => Turn) => setTurns((all) => all.map((t) => (t.id === turn.id ? fn(t) : t)))
    run(person, q, history, sessionId, update, setSessionId)
  }

  const consolidate = async () => {
    if (!sessionId) return
    setImproving(true)
    try {
      await api("/api/memory/improve", { method: "POST", json: { session_ids: [sessionId] } })
      toast.add({
        title: "Memory consolidated",
        description: "cognee.improve() moved this session's answers and ratings into your personal memory dataset.",
        type: "success",
      })
    } catch (error) {
      toast.add({ title: "Could not consolidate", description: (error as Error).message, type: "error" })
    } finally {
      setImproving(false)
    }
  }

  const openSource = (s: Source) => s.document && setOpen({ dataset: s.dataset, document: s.document })
  const allDatasets = datasets.filter((d) => !d.memory_of).map((d) => d.name)
  const readable = me?.readable.filter((d) => allDatasets.includes(d)) ?? []
  const notReadable = allDatasets.filter((d) => !readable.includes(d))

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <SiteHeader page="Ask the brain" />
      {!ready ? (
        <div className="p-8">
          <NeedsSetup />
        </div>
      ) : (
        <MessageScrollerProvider defaultScrollPosition="end" autoScroll>
          <MessageScroller className="min-h-0 flex-1">
            <MessageScrollerViewport aria-label="Conversation">
              <MessageScrollerContent className="mx-auto w-full max-w-3xl gap-8 px-4 py-8 sm:px-6">
                <MessageScrollerItem>
                  <div className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <h1 className="text-2xl font-semibold tracking-tight text-title">Ask as {me?.name ?? person}</h1>
                      {me?.roles.map((r) => (
                        <Badge key={r} variant="outline">
                          {r.replace(/_/g, " ")}
                        </Badge>
                      ))}
                    </div>
                    <p className="text-muted-foreground sm:text-sm">
                      The agent runs on {status?.ollama.chat_model} through Ollama. Every tool call goes through cognee with this
                      person's permissions, so it only searches the departments below. Switch the person in the sidebar to see
                      the answer change.
                    </p>
                    <DatasetBadges readable={readable} notReadable={notReadable} />
                  </div>
                </MessageScrollerItem>
                {turns.length === 0 && (
                  <MessageScrollerItem>
                    <div className="flex flex-col gap-2">
                      <span className="text-xs text-muted-foreground">Questions that need several documents</span>
                      <div className="flex flex-col items-start gap-1.5">
                        {status?.sample_questions.map((s) => (
                          <Button key={s.question} variant="secondary" className="h-auto py-2 text-left whitespace-normal" onClick={() => send(s.question)}>
                            <SparklesIcon data-icon="inline-start" />
                            {s.question}
                          </Button>
                        ))}
                      </div>
                    </div>
                  </MessageScrollerItem>
                )}
                {turns.map((turn) => (
                  <React.Fragment key={turn.id}>
                    <MessageScrollerItem>
                      <UserMessage text={turn.question} />
                    </MessageScrollerItem>
                    <MessageScrollerItem scrollAnchor>
                      <AgentReply
                        turn={turn}
                        sessionId={sessionId}
                        onOpenSource={openSource}
                        onRate={(rating) => setTurns((all) => all.map((t) => (t.id === turn.id ? { ...t, rating } : t)))}
                      />
                    </MessageScrollerItem>
                  </React.Fragment>
                ))}
              </MessageScrollerContent>
            </MessageScrollerViewport>
            <MessageScrollerButton />
          </MessageScroller>
          <div className="mx-auto w-full max-w-3xl px-4 pb-4 sm:px-6">
            <form
              onSubmit={(e) => {
                e.preventDefault()
                send(draft)
              }}
            >
              <InputGroup>
                <InputGroupTextarea
                  aria-label="Question"
                  rows={2}
                  value={draft}
                  placeholder="Ask about materials, suppliers, incidents, customers…"
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault()
                      send(draft)
                    }
                  }}
                />
                <InputGroupAddon align="block-end">
                  {sessionId && (
                    <InputGroupButton size="xs" onClick={consolidate} disabled={improving || busy}>
                      {improving ? <Spinner /> : <RefreshIcon />}
                      Consolidate memory
                    </InputGroupButton>
                  )}
                  {turns.length > 0 && (
                    <InputGroupButton
                      size="xs"
                      disabled={busy}
                      onClick={() => {
                        setTurns([])
                        setSessionId(null)
                      }}
                    >
                      New conversation
                    </InputGroupButton>
                  )}
                  <InputGroupText className="ml-auto text-xs max-sm:hidden">
                    {sessionId ? `Session ${sessionId.slice(-8)}` : "Enter to send"}
                  </InputGroupText>
                  <InputGroupButton type="submit" size="icon-xs" variant="default" aria-label="Send" disabled={busy || !draft.trim()}>
                    {busy ? <Spinner /> : <ArrowUpIcon />}
                  </InputGroupButton>
                </InputGroupAddon>
              </InputGroup>
            </form>
          </div>
        </MessageScrollerProvider>
      )}
      <DocumentSheet target={open} onClose={() => setOpen(null)} />
    </div>
  )
}
