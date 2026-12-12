// Prints the results tables (Markdown) from ../results/<config>.json.
//   node report.ts [--quick]  > ../results/tables.md
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { COMPARE } from "./lib.ts";

const quick = process.argv.includes("--quick");
const ORDER = ["eve-sqlite", "eve-python-sqlite", "eve-postgres", "eve-python-postgres"];
const runs = ORDER.map((name) => {
  const f = join(COMPARE, "results", `${name}${quick ? ".quick" : ""}.json`);
  return existsSync(f) ? { name, r: JSON.parse(readFileSync(f, "utf8")) } : undefined;
}).filter((x): x is { name: string; r: any } => x !== undefined);

const get = (o: any, path: string) => path.split(".").reduce((a, k) => (a == null ? a : a[k]), o);
const ms = (s: any) => (s && s.n ? `${s.p50} / ${s.p95} / ${s.p99}` : "–");
const val = (v: any) => (v === undefined || v === null ? "–" : typeof v === "object" ? JSON.stringify(v) : String(v));

function table(title: string, rows: [string, (r: any) => string][]) {
  console.log(`\n### ${title}\n`);
  console.log(`| | ${runs.map((x) => x.name).join(" | ")} |`);
  console.log(`|---|${runs.map(() => "---").join("|")}|`);
  for (const [label, f] of rows) console.log(`| ${label} | ${runs.map((x) => f(x.r)).join(" | ")} |`);
}

const p = (path: string) => (r: any) => ms(get(r, path));
const v = (path: string) => (r: any) => val(get(r, path));

console.log("Times are milliseconds, p50 / p95 / p99, measured by the client.");

table("Turn latency (zero model delay unless noted)", [
  ["text turn, new session: POST → first record", p("latency.text_new_session.firstRecord")],
  ["text turn, new session: POST → first delta", p("latency.text_new_session.firstDelta")],
  ["text turn, new session: POST → turn settled", p("latency.text_new_session.settled")],
  ["text turn: send → first record", p("latency.text.firstRecord")],
  ["text turn: send → first delta", p("latency.text.firstDelta")],
  ["text turn: send → turn settled", p("latency.text.settled")],
  ["tool turn: send → first delta", p("latency.tool.firstDelta")],
  ["tool turn: send → turn settled", p("latency.tool.settled")],
  ["32 tokens × 10 ms (320 ms of model time): first delta", p("latency.text_streamed_10ms.firstDelta")],
  ["32 tokens × 10 ms (320 ms of model time): settled", p("latency.text_streamed_10ms.settled")],
  ["send POST (202) alone", p("latency.text.post")],
]);

table("Per-step overhead (turn of k tool steps, 1 token answer)", [
  ["k = 1", p("steps.k1")],
  ["k = 5", p("steps.k5")],
  ["k = 20", p("steps.k20")],
  ["ms per extra step (fit of medians)", v("steps.perStepFromMedians.slope")],
]);

const tp = (c: string, f: (x: any) => string) => (r: any) => {
  const x = get(r, `throughput.${c}`);
  return x ? f(x) : "–";
};
const levels = ["c1", "c10", "c50", "c200"];
table(
  "Throughput: concurrent sessions, each running tool turns back to back (20 s)",
  levels.flatMap((c) => [
    [`${c.slice(1)} sessions: turns/s`, tp(c, (x) => `${x.turnsPerSecond}`)],
    [`${c.slice(1)} sessions: turn latency`, tp(c, (x) => ms(x.latency))],
    [`${c.slice(1)} sessions: server CPU % / peak RSS MB`, tp(c, (x) => `${x.server.cpuPercent} / ${x.server.rssPeakMB}`)],
    [`${c.slice(1)} sessions: errors / not completed`, tp(c, (x) => `${x.errors} / ${x.notCompleted}`)],
  ]) as [string, (r: any) => string][],
);

table("Memory and startup", [
  ["server RSS MB at start", (r) => (r.idleRssAtStart ? String(Math.round(r.idleRssAtStart.rss / 2 ** 20)) : "–")],
  ["server RSS MB after warm-up", (r) => (r.rssAfterWarmup ? String(Math.round(r.rssAfterWarmup.rss / 2 ** 20)) : "–")],
  ["server processes", v("idleRssAtStart.procs")],
  ["start → healthy (ms)", v("startupMs")],
]);

table("Approval round trip", [
  ["respond → tool started", p("approval.respondToToolStarted")],
  ["respond → tool settled", p("approval.respondToToolSettled")],
  ["respond → turn settled", p("approval.respondToTurnSettled")],
  ["paused turn's delivery ends without delivery.settled (of trials)", (r) => `${val(get(r, "approval.pausedTurnDeliveryHadNoSettled"))} of ${val(get(r, "approval.trials"))}`],
  ["respond delivery's stream reaches turn.settled (of trials)", (r) => `${val(get(r, "approval.respondDeliveryStreamReachedTurnSettled"))} of ${val(get(r, "approval.trials"))}`],
  ["respond delivery settles as", v("approval.respondDeliverySettledOutcomes")],
]);

table("Cancel mid-stream (1000 tokens × 5 ms, cancel after 20 deltas)", [
  ["cancel → model call stopped", p("cancel.cancelToModelStopped")],
  ["cancel → turn settled", p("cancel.cancelToTurnSettled")],
  ["deltas streamed after cancel", p("cancel.deltasAfterCancel")],
  ["outcomes", v("cancel.outcomes")],
  ["partial text kept / marked interrupted", (r) => `${val(get(r, "cancel.partialKept"))} / ${val(get(r, "cancel.partialMarkedInterrupted"))} of ${val(get(r, "cancel.trials"))}`],
  ["next turn works", v("cancel.nextTurnOk")],
]);

for (const variant of ["during_text", "during_tool"]) {
  table(`Steering ${variant === "during_text" ? "while the answer streams (300 tokens × 5 ms)" : "while a 2 s tool runs (turn of 2 tool steps)"}`, [
    ["steer → old model call settled", p(`steer.${variant}.steerToOldModelSettled`)],
    ["steer → message consumed", p(`steer.${variant}.steerToConsumed`)],
    ["steer → first delta of the new answer", p(`steer.${variant}.steerToFirstNewDelta`)],
    ["steer → turn settled", p(`steer.${variant}.steerToSettled`)],
    ["applied in the same turn (of trials)", (r) => `${val(get(r, `steer.${variant}.appliedInSameTurn`))} of ${val(get(r, `steer.${variant}.trials`))}`],
    ["first answer tokens (p50) / interrupted", (r) => `${val(get(r, `steer.${variant}.firstAnswerTokensP50`))} / ${val(get(r, `steer.${variant}.firstAnswerInterrupted`))}`],
    ["tool calls run (p50)", v(`steer.${variant}.toolCallsP50`)],
  ]);
}

table("Reconnect (drop the stream after 10 deltas, resume at the next line)", [
  ["resumed to turn.settled (of trials)", (r) => `${val(get(r, "reconnect.resumedToSettled"))} of ${val(get(r, "reconnect.trials"))}`],
  ["client lines identical to stored stream", v("reconnect.identicalToStoredStream")],
  ["trials with lost / duplicated facts", (r) => `${val(get(r, "reconnect.trialsWithLostFacts"))} / ${val(get(r, "reconnect.trialsWithDuplicatedFacts"))}`],
  ["delta text equals final text", v("reconnect.deltaTextMatchesFinal")],
  ["progress lines stored for 200 tokens (p50)", v("reconnect.progressLinesInStoredStreamP50")],
  ["reopen → first line", p("reconnect.reopenToFirstLine")],
]);

for (const variant of ["during_tool", "during_stream"]) {
  table(`Crash: kill -9 ${variant === "during_tool" ? "500 ms into a 2 s tool" : "after 50 of 400 streamed tokens (10 ms each)"}, restart`, [
    ["restart → healthy (ms)", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => x.restartMs ?? "–").join(", ") || "–"],
    ["kill → turn settled (ms)", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => x.killToSettledMs ?? "never").join(", ") || "–"],
    ["turn outcome", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => x.outcome ?? "–").join(", ") || "–"],
    ["tool body runs (started / finished)", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => `${x.toolBodyStarts}/${x.toolBodyEnds}`).join(", ") || "–"],
    ["call.settled outcomes", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => (x.callSettled ?? []).join("+") || "none").join(", ") || "–"],
    ["model calls started", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => x.modelStarts).join(", ") || "–"],
    ["replies recorded", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => (x.replies ?? []).join("+")).join(", ") || "–"],
    ["lines read before the kill still stored at the same positions", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => val(x.beforeKillStillStored)).join(", ") || "–"],
    ["client's delta text equals the final text", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => val(x.clientDeltaTextMatchesFinal)).join(", ") || "–"],
    ["next turn works", (r) => (get(r, `crash.${variant}`) ?? []).map((x: any) => val(x.nextTurnOk)).join(", ") || "–"],
  ]);
}

table("Stream contract checker (eve's TypeScript checker, every recorded stream)", [
  ["sessions / lines checked", (r) => `${val(get(r, "checker.sessions"))} / ${val(get(r, "checker.lines"))}`],
  ["sessions with violations", v("checker.sessionsWithViolations")],
  ["first violation per session", (r) => {
    const f = get(r, "checker.firstViolationPerSession");
    return f && Object.keys(f).length ? Object.entries(f).map(([k, n]) => `${n}× ${k.replace(/\|/g, "/")}`).join("; ") : "none";
  }],
]);
