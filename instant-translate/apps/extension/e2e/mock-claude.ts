/** A stand-in for the Claude Messages API, used by the end-to-end test and the demo recording. */
import type { Route } from "playwright"

export const DICTIONARY: Record<string, string> = {
  "Startseite": "Home",
  "Alle Dienstleistungen anzeigen": "Show all services",
  "Dienstleistungen": "Services",
  "Kontakt": "Contact",
  "Wohnsitz anmelden": "Register your address",
  "Wenn Sie in eine Wohnung einziehen, müssen Sie sich innerhalb von <g1>zwei Wochen</g1> beim <g2>Bürgeramt</g2> anmelden.":
    "When you move into a flat, you must register at the <g2>Bürgeramt</g2> (citizens' office) within <g1>two weeks</g1>.",
  "Bringen Sie Ihren Ausweis und die Wohnungsgeberbestätigung mit.":
    "Bring your ID and the landlord's confirmation (Wohnungsgeberbestätigung).",
  "Dienstleistung suchen": "Search services",
  "Weitere Optionen": "More options",
  "Mehr anzeigen": "Show more",
  "Termin vereinbaren": "Book an appointment",
  "Formular herunterladen": "Download the form",
  "Häufige Fragen": "Frequently asked questions",
  "Die Anmeldung ist kostenlos.": "Registration is free.",
  "Weitere Einträge laden": "Load more entries",
}

/** Segment lines of every request, in order. */
export const requests: string[][] = []

/** Delay before each response, in milliseconds; the demo recording sets this to look like real latency. */
export const latency = { min: 0, max: 0 }

/** Answers a Messages API request with a server-sent event stream, one translated line at a time. */
export async function mockClaude(route: Route): Promise<void> {
  // The extension warms the connection with a HEAD request.
  if (route.request().method() !== "POST") return route.fulfill({ status: 200 })
  const body = JSON.parse(route.request().postData() ?? "{}") as { messages: { content: string }[] }
  const prompt = body.messages[0]?.content ?? ""
  const lines = prompt.split("\n").filter((line) => line.startsWith("⟦"))
  requests.push(lines)
  const output = lines
    .map((line) => {
      const [, index, text] = /^⟦(\d+)(?:\|[^⟧]*)?⟧ (.*)$/.exec(line) ?? []
      const entry = /^Eintrag Nummer (\d+)$/.exec(text ?? "")
      return `⟦${index}⟧ ${DICTIONARY[text ?? ""] ?? (entry ? `Entry number ${entry[1]}` : `[EN] ${text}`)}`
    })
    .join("\n")

  const events: [string, unknown][] = [
    ["message_start", { type: "message_start", message: { id: "msg_test", type: "message", role: "assistant", model: "claude-opus-5-5", content: [], stop_reason: null, stop_sequence: null, usage: { input_tokens: 10, output_tokens: 0 } } }],
    ["content_block_start", { type: "content_block_start", index: 0, content_block: { type: "text", text: "" } }],
    // Split mid-line so the client has to join partial lines.
    ...output.match(/[\s\S]{1,17}/g)!.map((chunk): [string, unknown] => ["content_block_delta", { type: "content_block_delta", index: 0, delta: { type: "text_delta", text: chunk } }]),
    ["content_block_stop", { type: "content_block_stop", index: 0 }],
    ["message_delta", { type: "message_delta", delta: { stop_reason: "end_turn", stop_sequence: null }, usage: { output_tokens: 50 } }],
    ["message_stop", { type: "message_stop" }],
  ]
  if (latency.max) await new Promise((done) => setTimeout(done, latency.min + Math.random() * (latency.max - latency.min)))
  await route.fulfill({
    status: 200,
    headers: { "content-type": "text/event-stream", "access-control-allow-origin": "*" },
    body: events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join(""),
  })
}

