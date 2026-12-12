// Head-to-head benchmark of eve and eve-python over HTTP, with eve's own
// TypeScript client (eve/client) for every turn on both sides.
//
//   node bench.ts [--configs a,b] [--scenarios x,y] [--quick]
//
// Configs: eve-sqlite, eve-python-sqlite, eve-python-postgres, eve-postgres.
// Results: ../results/<config>.json. Run ../run.sh for the whole thing.
import { Client } from "eve/client";
import { mkdirSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { execFileSync } from "node:child_process";
import os from "node:os";
import {
  CONFIGS,
  COMPARE,
  REPO,
  SCRATCH,
  TOKEN,
  type ConfigDef,
  type Server,
  Sampler,
  buildEve,
  factsOf,
  fit,
  fullStream,
  kill9,
  now,
  rawStream,
  resetState,
  round,
  sleep,
  startServer,
  stats,
  stopServer,
  toolLog,
  treeStats,
  typesOf,
  withTimeout,
} from "./lib.ts";

const args = process.argv.slice(2);
const opt = (name: string) => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 ? args[i + 1] : undefined;
};
const QUICK = args.includes("--quick");
const ALL_SCENARIOS = ["latency", "steps", "approval", "cancel", "steer", "reconnect", "throughput", "crash", "checker"];
const configs = (opt("configs") ?? "eve-sqlite,eve-python-sqlite,eve-python-postgres,eve-postgres").split(",");
const scenarios = (opt("scenarios") ?? ALL_SCENARIOS.join(",")).split(",");
const N = (full: number, quick: number) => (QUICK ? quick : full);
// eve's Postgres world releases a dead worker's job after 300 s, so wait longer than that.
const CRASH_WAIT_MS = Number(opt("crash-wait-ms") ?? 400_000);

const bench = (d: Record<string, unknown>) => `bench ${JSON.stringify(d)}`;
const sessionIds = new Set<string>();
let errors: string[] = [];

function client(server: Server) {
  return new Client({ baseUrl: server.base, auth: { bearer: TOKEN } });
}

const log = (...a: unknown[]) => console.log(new Date().toISOString().slice(11, 19), ...a);

// ---------- one turn through the client ----------

interface TurnTimes {
  post: number;
  firstRecord: number;
  firstDelta: number;
  settled: number;
  outcome?: string;
  turnId?: string;
}

/** Reads a delivery's events until its turn settles (or pauses). */
async function readTurn(events: AsyncIterable<any>, t0: number, tPost: number, stopOnPause = false): Promise<TurnTimes> {
  const t: TurnTimes = { post: tPost - t0, firstRecord: NaN, firstDelta: NaN, settled: NaN };
  for await (const e of events) {
    const at = now() - t0;
    if (Number.isNaN(t.firstRecord)) t.firstRecord = at;
    if (e.type === "content.delta" && Number.isNaN(t.firstDelta)) t.firstDelta = at;
    if (e.type === "turn.started") t.turnId = e.data.turnId;
    if (e.type === "turn.settled") {
      t.settled = at;
      t.outcome = e.data.outcome;
      break;
    }
    if (stopOnPause && e.type === "turn.paused") {
      t.settled = at;
      t.outcome = "paused";
      break;
    }
  }
  return t;
}

async function newSessionTurn(c: Client, message: string): Promise<{ session: any; t: TurnTimes }> {
  return withTimeout(30_000, "new session turn", async (signal) => {
    const t0 = now();
    const { session, delivery } = await c.sessions.create({ message });
    sessionIds.add(session.id);
    const tPost = now();
    const t = await readTurn(delivery.stream({ signal }), t0, tPost);
    return { session, t };
  });
}

async function sendTurn(session: any, message: string, timeoutMs = 30_000): Promise<TurnTimes> {
  return withTimeout(timeoutMs, "turn", async (signal) => {
    const t0 = now();
    const d = await session.send(message);
    const tPost = now();
    return readTurn(d.stream({ signal }), t0, tPost);
  });
}

async function createIdle(c: Client) {
  const { session } = await c.sessions.create();
  sessionIds.add(session.id);
  return session;
}

function summarize(ts: TurnTimes[]) {
  return {
    post: stats(ts.map((t) => t.post)),
    firstRecord: stats(ts.map((t) => t.firstRecord)),
    firstDelta: stats(ts.map((t) => t.firstDelta)),
    settled: stats(ts.map((t) => t.settled)),
    notCompleted: ts.filter((t) => t.outcome !== "completed").length,
  };
}

// ---------- scenarios ----------

async function warmup(server: Server) {
  const c = client(server);
  const s = await createIdle(c);
  for (let i = 0; i < N(30, 10); i++) await sendTurn(s, bench({ tools: i % 2, tokens: 8 }));
}

async function latency(server: Server) {
  const c = client(server);
  const variants: Record<string, { msg: string; n: number; fresh?: boolean }> = {
    text_new_session: { msg: bench({ tools: 0, tokens: 32 }), n: N(200, 30), fresh: true },
    text: { msg: bench({ tools: 0, tokens: 32 }), n: N(200, 30) },
    tool: { msg: bench({ tools: 1, tokens: 32 }), n: N(200, 30) },
    text_streamed_10ms: { msg: bench({ tools: 0, tokens: 32, delay_ms: 10 }), n: N(50, 10) },
  };
  const out: Record<string, unknown> = {};
  for (const [name, v] of Object.entries(variants)) {
    const ts: TurnTimes[] = [];
    let session: any;
    for (let i = 0; i < v.n; i++) {
      try {
        if (v.fresh) {
          ts.push((await newSessionTurn(c, v.msg)).t);
        } else {
          if (i % 20 === 0) session = await createIdle(c);
          ts.push(await sendTurn(session, v.msg));
        }
      } catch (e) {
        errors.push(`latency/${name}: ${e}`);
      }
    }
    out[name] = { ...summarize(ts), errors: v.n - ts.length };
    log(`  latency ${name}: settled p50 ${(out[name] as any).settled.p50} ms`);
  }
  return out;
}

async function steps(server: Server) {
  const c = client(server);
  const ks = [1, 5, 20];
  const out: Record<string, unknown> = {};
  const points: [number, number][] = [];
  for (const k of ks) {
    const ts: TurnTimes[] = [];
    let session: any;
    for (let i = 0; i < N(30, 8); i++) {
      if (i % 10 === 0) session = await createIdle(c);
      try {
        const t = await sendTurn(session, bench({ tools: k, tokens: 1 }), 60_000);
        ts.push(t);
        points.push([k, t.settled]);
      } catch (e) {
        errors.push(`steps/${k}: ${e}`);
      }
    }
    out[`k${k}`] = summarize(ts).settled;
  }
  // Per-step cost from medians (robust to outliers) and from all points.
  const med = ks.map((k) => [k, (out[`k${k}`] as any).p50] as [number, number]);
  return { ...out, perStepFromMedians: fit(med), perStepAllPoints: fit(points) };
}

/** Reads the session stream from the handle's cursor until `stop` says so. */
async function follow(session: any, signal: AbortSignal, stop: (e: any, at: number) => boolean, t0: number) {
  for await (const e of session.stream({ signal })) {
    if (stop(e, now() - t0)) return;
  }
}

async function approval(server: Server) {
  const c = client(server);
  const rows: any[] = [];
  let respondStreamHadTurnSettled = 0;
  let respondDeliverySettledOutcome: Record<string, number> = {};
  let firstDeliveryEndedWithoutSettled = 0;
  for (let i = 0; i < N(50, 8); i++) {
    try {
      await withTimeout(30_000, "approval", async (signal) => {
        const session = await createIdle(c);
        const d = await session.send(bench({ tools: 1, tool: "approve_action", tokens: 8 }));
        let interactionId: string | undefined;
        let sawDeliverySettled = false;
        for await (const e of d.stream({ signal })) {
          if (e.type === "interaction.opened") interactionId = e.data.interactionId;
          if (e.type === "delivery.settled") sawDeliverySettled = true;
          if (e.type === "turn.paused") break;
        }
        if (!sawDeliverySettled) {
          // Does a delivery.settled (awaiting-input) follow turn.paused? eve sends one.
          const ac = new AbortController();
          setTimeout(() => ac.abort(), 300);
          try {
            for await (const e of session.stream({ signal: ac.signal, reconnect: false })) {
              if (e.type === "delivery.settled") sawDeliverySettled = true;
            }
          } catch {}
        }
        if (!sawDeliverySettled) firstDeliveryEndedWithoutSettled++;
        const t0 = now();
        const r = await session.respond([{ interactionId, optionId: "approve" }]);
        const row: any = { post: now() - t0 };
        // The respond delivery's own stream: eve ends it when the turn ends.
        for await (const e of r.stream({ signal })) {
          const at = now() - t0;
          if (e.type === "call.started" && row.toolStarted === undefined) row.toolStarted = at;
          if (e.type === "call.settled" && row.toolSettled === undefined) row.toolSettled = at;
          if (e.type === "turn.settled") {
            row.turnSettled = at;
            respondStreamHadTurnSettled++;
          }
          if (e.type === "delivery.settled" && e.data.deliveryId === r.deliveryId) {
            respondDeliverySettledOutcome[e.data.outcome] = (respondDeliverySettledOutcome[e.data.outcome] ?? 0) + 1;
          }
        }
        if (row.turnSettled === undefined) {
          await follow(session, signal, (e, at) => {
            if (e.type === "call.started" && row.toolStarted === undefined) row.toolStarted = at;
            if (e.type === "call.settled" && row.toolSettled === undefined) row.toolSettled = at;
            if (e.type === "turn.settled") {
              row.turnSettled = at;
              return true;
            }
            return false;
          }, t0);
        }
        rows.push(row);
      });
    } catch (e) {
      errors.push(`approval: ${e}`);
    }
  }
  return {
    respondPost: stats(rows.map((r) => r.post)),
    respondToToolStarted: stats(rows.map((r) => r.toolStarted)),
    respondToToolSettled: stats(rows.map((r) => r.toolSettled)),
    respondToTurnSettled: stats(rows.map((r) => r.turnSettled)),
    trials: rows.length,
    pausedTurnDeliveryHadNoSettled: firstDeliveryEndedWithoutSettled,
    respondDeliveryStreamReachedTurnSettled: respondStreamHadTurnSettled,
    respondDeliverySettledOutcomes: respondDeliverySettledOutcome,
  };
}

async function cancel(server: Server) {
  const c = client(server);
  const rows: any[] = [];
  for (let i = 0; i < N(30, 6); i++) {
    try {
      await withTimeout(30_000, "cancel", async (signal) => {
        const session = await createIdle(c);
        const d = await session.send(bench({ tools: 0, tokens: 1000, delay_ms: 5 }));
        let turnId: string | undefined;
        let deltas = 0;
        let streamed = "";
        let t0 = 0;
        const row: any = {};
        let cancelP: Promise<any> | undefined;
        for await (const e of d.stream({ signal })) {
          if (e.type === "turn.started") turnId = e.data.turnId;
          if (e.type === "content.delta") {
            deltas++;
            streamed += e.data.delta;
            if (t0) row.deltasAfterCancel = (row.deltasAfterCancel ?? 0) + 1;
            if (deltas === 20 && !t0) {
              t0 = now();
              cancelP = session.cancel({ turnId }).then(() => (row.post = now() - t0));
            }
          }
          if (e.type === "model.settled" && t0 && row.modelStopped === undefined) row.modelStopped = now() - t0;
          if (e.type === "content.completed") {
            row.partialKept = e.data.value.length > 0 && e.data.value.length < 1000 * 4;
            row.partialLength = e.data.value.split(" ").length;
            row.interruptedFlag = e.data.interrupted === true;
            row.partialMatchesStreamed = e.data.value.startsWith(streamed.slice(0, 40));
          }
          if (e.type === "turn.settled") {
            row.settled = now() - t0;
            row.outcome = e.data.outcome;
            break;
          }
        }
        await cancelP;
        // A follow-up turn must still work.
        const next = await sendTurn(session, bench({ tools: 0, tokens: 2 }));
        row.nextTurnOk = next.outcome === "completed";
        rows.push(row);
      });
    } catch (e) {
      errors.push(`cancel: ${e}`);
    }
  }
  const count = (f: (r: any) => boolean) => rows.filter(f).length;
  return {
    trials: rows.length,
    cancelPost: stats(rows.map((r) => r.post)),
    cancelToModelStopped: stats(rows.map((r) => r.modelStopped)),
    cancelToTurnSettled: stats(rows.map((r) => r.settled)),
    deltasAfterCancel: stats(rows.map((r) => r.deltasAfterCancel ?? 0)),
    outcomes: Object.fromEntries([...new Set(rows.map((r) => r.outcome))].map((o) => [o, count((r) => r.outcome === o)])),
    partialKept: count((r) => r.partialKept),
    partialMarkedInterrupted: count((r) => r.interruptedFlag),
    nextTurnOk: count((r) => r.nextTurnOk),
  };
}

/** Steering: a message sent while a turn runs (turnPolicy "steer"). */
async function steer(server: Server) {
  const c = client(server);
  const out: Record<string, unknown> = {};
  for (const variant of ["during_text", "during_tool"]) {
    const rows: any[] = [];
    for (let i = 0; i < N(20, 4); i++) {
      try {
        await withTimeout(30_000, "steer", async (signal) => {
          const session = await createIdle(c);
          const first =
            variant === "during_text"
              ? bench({ tools: 0, tokens: 300, delay_ms: 5 })
              : bench({ tools: 2, tool: "slow_lookup", tokens: 4 });
          const d = await session.send(first);
          let t0 = 0;
          let steerDelivery: string | undefined;
          let steerP: Promise<any> | undefined;
          const row: any = { firstReplyTokens: undefined, turns: new Set<string>(), toolCalls: 0 };
          let deltas = 0;
          let steerTurn: string | undefined;
          let firstTurn: string | undefined;
          const fire = () => {
            t0 = now();
            steerP = session
              .send(bench({ tools: 0, tokens: 4 }), { turnPolicy: "steer" })
              .then((r: any) => {
                row.post = now() - t0;
                steerDelivery = r.deliveryId;
              });
          };
          let steerConsumed = false;
          for await (const e of session.stream({ signal })) {
            const at = t0 ? now() - t0 : NaN;
            if (e.type === "turn.started") {
              row.turns.add(e.data.turnId);
              firstTurn ??= e.data.turnId;
            }
            if (e.type === "content.delta") {
              deltas++;
              if (variant === "during_text" && deltas === 20 && !t0) fire();
              if (steerConsumed && row.firstNewDelta === undefined) row.firstNewDelta = at;
            }
            if (e.type === "call.started") {
              row.toolCalls++;
              if (variant === "during_tool" && !t0) setTimeout(fire, 300);
            }
            if (e.type === "model.settled" && t0 && row.oldModelSettled === undefined) {
              row.oldModelSettled = at;
              row.oldModelOutcome = e.data.outcome;
            }
            if (e.type === "content.completed" && row.firstReplyTokens === undefined) {
              row.firstReplyTokens = e.data.value.split(" ").length;
              row.firstReplyInterrupted = e.data.interrupted === true;
            }
            if (e.type === "delivery.consumed" && t0 && e.data.deliveryId !== d.deliveryId) {
              await steerP;
              if (e.data.deliveryId === steerDelivery) {
                steerConsumed = true;
                row.consumed = at;
                steerTurn = e.data.turnId;
              }
            }
            if (e.type === "turn.settled" && steerConsumed && e.data.turnId === steerTurn) {
              row.settled = at;
              break;
            }
          }
          row.sameTurn = steerTurn === firstTurn;
          row.turns = row.turns.size;
          rows.push(row);
        });
      } catch (e) {
        errors.push(`steer/${variant}: ${e}`);
      }
    }
    const count = (f: (r: any) => boolean) => rows.filter(f).length;
    out[variant] = {
      trials: rows.length,
      steerPost: stats(rows.map((r) => r.post)),
      steerToOldModelSettled: stats(rows.map((r) => r.oldModelSettled)),
      steerToConsumed: stats(rows.map((r) => r.consumed)),
      steerToFirstNewDelta: stats(rows.map((r) => r.firstNewDelta)),
      steerToSettled: stats(rows.map((r) => r.settled)),
      appliedInSameTurn: count((r) => r.sameTurn),
      firstAnswerTokensP50: stats(rows.map((r) => r.firstReplyTokens ?? 0)).p50,
      firstAnswerInterrupted: count((r) => r.firstReplyInterrupted),
      toolCallsP50: stats(rows.map((r) => r.toolCalls)).p50,
    };
  }
  return out;
}

/** Drops the stream mid-turn and resumes from the next unread line. */
async function reconnect(server: Server) {
  const c = client(server);
  const rows: any[] = [];
  for (let i = 0; i < N(20, 4); i++) {
    try {
      await withTimeout(30_000, "reconnect", async (signal) => {
        const session = await createIdle(c);
        const start = (await fullStream(server.base, session.id)).length;
        await session.send(bench({ tools: 1, tokens: 200, delay_ms: 5 }));
        const got: string[] = [];
        let deltas = 0;
        const ac = new AbortController();
        signal.addEventListener("abort", () => ac.abort());
        let early = false;
        try {
          for await (const l of rawStream(server.base, session.id, { startIndex: start, signal: ac.signal })) {
            got.push(l.text);
            if (typesOf(l.json).includes("turn.settled")) {
              early = true;
              break;
            }
            if (l.json.progress?.type === "content.delta" && ++deltas === 10) {
              ac.abort();
              break;
            }
          }
        } catch {}
        if (early) throw new Error("the turn settled before the drop");
        const dropAt = got.length;
        const t0 = now();
        let gap = NaN;
        let settled = false;
        for await (const l of rawStream(server.base, session.id, { startIndex: start + got.length, signal })) {
          if (Number.isNaN(gap)) gap = now() - t0;
          got.push(l.text);
          if (typesOf(l.json).includes("turn.settled")) {
            settled = true;
            break;
          }
        }
        const full = (await fullStream(server.base, session.id)).slice(start).map((l) => l.text);
        const end = full.findIndex((t) => t.includes('"turn.settled"'));
        const ref = full.slice(0, end + 1);
        const facts = (xs: string[]) => xs.filter((t) => t.startsWith('{"at"') || t.includes('"facts"'));
        const progress = (xs: string[]) => xs.filter((t) => t.includes('"progress"'));
        const gf = facts(got);
        const rf = facts(ref);
        const seen = new Set(gf);
        const text = (xs: string[]) =>
          xs
            .map((t) => JSON.parse(t))
            .filter((j) => j.progress?.type === "content.delta")
            .map((j) => j.progress.data.delta)
            .join("");
        const finalValue = ref
          .map((t) => JSON.parse(t))
          .flatMap((j) => factsOf(j))
          .filter((f) => f.type === "content.completed")
          .map((f) => f.data.value)
          .at(-1);
        rows.push({
          settled,
          gap,
          dropAt,
          identical: got.length === ref.length && got.every((t, k) => t === ref[k]),
          lostFacts: rf.filter((t) => !seen.has(t)).length,
          duplicatedFacts: gf.length - seen.size,
          progressReceived: progress(got).length,
          progressStored: progress(ref).length,
          deltaTextMatchesFinal: text(got) === finalValue,
        });
      });
    } catch (e) {
      errors.push(`reconnect: ${e}`);
    }
  }
  const count = (f: (r: any) => boolean) => rows.filter(f).length;
  return {
    trials: rows.length,
    resumedToSettled: count((r) => r.settled),
    identicalToStoredStream: count((r) => r.identical),
    trialsWithLostFacts: count((r) => r.lostFacts > 0),
    trialsWithDuplicatedFacts: count((r) => r.duplicatedFacts > 0),
    deltaTextMatchesFinal: count((r) => r.deltaTextMatchesFinal),
    progressLinesInStoredStreamP50: stats(rows.map((r) => r.progressStored)).p50,
    reopenToFirstLine: stats(rows.map((r) => r.gap)),
  };
}

async function throughput(server: Server) {
  const c = client(server);
  const levels = QUICK ? [1, 10, 50] : [1, 10, 50, 200];
  const durationMs = N(20_000, 5_000);
  const out: Record<string, unknown> = {};
  for (const conc of levels) {
    const sessions = await Promise.all(Array.from({ length: conc }, () => createIdle(c)));
    // Warm each session with one turn, then measure.
    await Promise.all(sessions.map((s) => sendTurn(s, bench({ tools: 1, tokens: 8 }), 60_000).catch(() => {})));
    const lat: number[] = [];
    let errs = 0;
    let notCompleted = 0;
    const sampler = new Sampler(server.pid);
    const cpu0 = process.cpuUsage();
    const t0 = now();
    sampler.start();
    const stopAt = t0 + durationMs;
    await Promise.all(
      sessions.map(async (s) => {
        while (now() < stopAt) {
          try {
            const t = await sendTurn(s, bench({ tools: 1, tokens: 8 }), 60_000);
            if (now() <= stopAt + 60_000) lat.push(t.settled);
            if (t.outcome !== "completed") notCompleted++;
          } catch (e) {
            errs++;
            if (errs <= 3) errors.push(`throughput/${conc}: ${e}`);
          }
        }
      }),
    );
    const elapsed = now() - t0;
    const res = sampler.stop();
    const cu = process.cpuUsage(cpu0);
    out[`c${conc}`] = {
      turnsPerSecond: round(lat.length / (elapsed / 1000), 1),
      turns: lat.length,
      errors: errs,
      notCompleted,
      latency: stats(lat),
      server: res,
      clientCpuPercent: round(((cu.user + cu.system) / 1000 / elapsed) * 100, 1),
    };
    log(`  throughput c=${conc}: ${(out[`c${conc}`] as any).turnsPerSecond} turns/s, p50 ${(out[`c${conc}`] as any).latency.p50} ms, cpu ${res.cpuPercent}%`);
  }
  // Idle memory with every session parked.
  out.idleRss = treeStats(server.pid);
  return out;
}

/** kill -9 mid-turn, restart, and see what happened to the turn. */
async function crash(cfg: ConfigDef, serverRef: { s: Server }) {
  const out: Record<string, unknown> = {};
  for (const variant of ["during_tool", "during_stream"]) {
    const rows: any[] = [];
    for (let i = 0; i < N(2, 1); i++) {
      const row: any = { variant };
      try {
        const c = client(serverRef.s);
        const session = await createIdle(c);
        const start = (await fullStream(serverRef.s.base, session.id)).length;
        const toolLines0 = existsSync(toolLog(cfg)) ? readFileSync(toolLog(cfg), "utf8").split("\n").filter(Boolean).length : 0;
        await session.send(
          variant === "during_tool"
            ? bench({ tools: 1, tool: "slow_lookup", tokens: 8 })
            : bench({ tools: 0, tokens: 400, delay_ms: 10 }),
        );
        let index = start;
        let deltas = 0;
        let turnId: string | undefined;
        let killAt = 0;
        const before: string[] = [];
        const after: string[] = [];
        const ac = new AbortController();
        try {
          for await (const l of rawStream(serverRef.s.base, session.id, { startIndex: start, signal: ac.signal })) {
            index++;
            before.push(l.text);
            for (const f of factsOf(l.json)) if (f.type === "turn.started") turnId = f.data.turnId;
            const types = typesOf(l.json);
            if (variant === "during_tool" && types.includes("call.started")) {
              await sleep(500);
              break;
            }
            if (variant === "during_stream" && types.includes("content.delta") && ++deltas === 50) break;
          }
        } catch {}
        ac.abort();
        killAt = now();
        kill9(serverRef.s);
        await sleep(100);
        serverRef.s = await startServer(cfg, `${cfg.name}.crash`);
        row.restartMs = round(now() - killAt);
        // Reconnect and wait for the turn to settle.
        let settled = false;
        await withTimeout(CRASH_WAIT_MS, "crash recovery", async (signal) => {
          for (;;) {
            try {
              for await (const l of rawStream(serverRef.s.base, session.id, { startIndex: index, signal })) {
                index++;
                after.push(l.text);
                for (const f of factsOf(l.json)) {
                  if (f.type === "turn.settled" && f.data.turnId === turnId) {
                    settled = true;
                    row.outcome = f.data.outcome;
                  }
                }
                if (settled) break;
              }
            } catch (e) {
              if (signal.aborted) throw e;
            }
            if (settled) return;
            await sleep(100);
          }
        }).catch((e) => {
          row.error = String(e);
        });
        row.settled = settled;
        row.killToSettledMs = settled ? round(now() - killAt) : null;
        await sleep(300);
        const fullLines = (await fullStream(serverRef.s.base, session.id)).slice(start);
        const full = fullLines.map((l) => l.json);
        // Lines the client read before the kill must still be the stored lines
        // at the same positions, or a reconnecting client gets a gap or repeats.
        row.linesReadBeforeKill = before.length;
        row.beforeKillStillStored = before.every((t, k) => fullLines[k]?.text === t);
        row.clientViewMatchesStored = [...before, ...after].every((t, k) => fullLines[k]?.text === t);
        const deltaText = (xs: any[]) => xs.filter((j) => j.progress?.type === "content.delta").map((j) => j.progress.data.delta).join("");
        const finalText = full.flatMap((j) => factsOf(j)).filter((f) => f.type === "content.completed").map((f) => f.data.value).join("");
        row.clientDeltaTextMatchesFinal = deltaText([...before, ...after].map((t) => JSON.parse(t))) === finalText;
        const facts = full.flatMap((j) => factsOf(j));
        row.turnSettledCount = facts.filter((f) => f.type === "turn.settled").length;
        row.modelStarts = facts.filter((f) => f.type === "model.started").length;
        row.callSettled = facts.filter((f) => f.type === "call.settled").map((f) => f.data.outcome);
        row.replies = facts.filter((f) => f.type === "content.completed").map((f) => `${f.data.value.split(" ").length} tokens${f.data.interrupted ? " (interrupted)" : ""}`);
        const toolLines = existsSync(toolLog(cfg)) ? readFileSync(toolLog(cfg), "utf8").split("\n").filter(Boolean).slice(toolLines0) : [];
        row.toolBodyStarts = toolLines.filter((l) => l.includes('"start"')).length;
        row.toolBodyEnds = toolLines.filter((l) => l.includes('"end"')).length;
        // A follow-up turn on the same session.
        try {
          const next = await sendTurn(session, bench({ tools: 0, tokens: 2 }), 30_000);
          row.nextTurnOk = next.outcome === "completed";
        } catch (e) {
          row.nextTurnOk = false;
        }
      } catch (e) {
        row.error = String(e);
      }
      rows.push(row);
      log(`  crash ${variant}: ${JSON.stringify(row)}`);
    }
    out[variant] = rows;
  }
  return out;
}

async function checker(server: Server, cfg: ConfigDef) {
  const evePath = new URL("./node_modules/eve/dist/src/protocol/session-events/", import.meta.url);
  const { createStreamChecker } = await import(new URL("checker.js", evePath).href);
  const { schemaViolation } = await import(new URL("schemas.js", evePath).href);
  const dir = join(SCRATCH, "streams", cfg.name);
  rmSync(dir, { recursive: true, force: true });
  mkdirSync(dir, { recursive: true });
  const byRule: Record<string, number> = {};
  // The first violation in each session is the root cause; later ones are
  // often knock-on effects (a fact the checker rejected was never folded).
  const firstByRule: Record<string, number> = {};
  const examples: unknown[] = [];
  let lines = 0;
  let bad = 0;
  for (const sid of sessionIds) {
    let all;
    try {
      all = await fullStream(server.base, sid);
    } catch (e) {
      errors.push(`checker/${sid}: ${e}`);
      continue;
    }
    writeFileSync(join(dir, `${sid}.ndjson`), all.map((l) => l.text).join("\n") + "\n");
    const ck = createStreamChecker({ validate: schemaViolation });
    const vs: any[] = [];
    all.forEach((l, i) => vs.push(...ck.check(l.json, i)));
    lines += all.length;
    if (vs.length) {
      bad++;
      const k = `${vs[0].rule}: ${vs[0].type ?? ""} ${String(vs[0].message).split("\n").join(" ")}`;
      firstByRule[k] = (firstByRule[k] ?? 0) + 1;
    }
    for (const v of vs) {
      byRule[v.rule] = (byRule[v.rule] ?? 0) + 1;
      if (examples.length < 12) examples.push({ session: sid, ...v });
    }
  }
  return { sessions: sessionIds.size, lines, sessionsWithViolations: bad, violationsByRule: byRule, firstViolationPerSession: firstByRule, examples, streamsDir: dir };
}

// ---------- main ----------

function environment() {
  const git = (a: string[]) => {
    try {
      return execFileSync("git", a, { cwd: REPO }).toString().trim();
    } catch {
      return "unknown";
    }
  };
  return {
    date: new Date().toISOString(),
    node: process.version,
    python: execFileSync(join(REPO, ".venv", "bin", "python"), ["-V"]).toString().trim(),
    eve: JSON.parse(readFileSync(new URL("./node_modules/eve/package.json", import.meta.url), "utf8")).version,
    evePythonCommit: git(["rev-parse", "--short", "HEAD"]),
    evePythonDirty: git(["status", "--porcelain", "--", "src"]).split("\n").filter(Boolean).length,
    cpu: os.cpus()[0]?.model,
    cpus: os.cpus().length,
    memGB: round(os.totalmem() / 2 ** 30, 1),
    quick: QUICK,
  };
}

const resultsDir = join(COMPARE, "results");
mkdirSync(resultsDir, { recursive: true });
mkdirSync(SCRATCH, { recursive: true });

for (const name of configs) {
  const cfg = CONFIGS[name];
  if (!cfg) throw new Error(`unknown config ${name}`);
  log(`== ${name}: ${cfg.how}`);
  sessionIds.clear();
  errors = [];
  resetState(cfg);
  if (cfg.side === "eve") buildEve(cfg);
  const ref = { s: await startServer(cfg) };
  const result: Record<string, unknown> = { config: cfg, environment: environment(), startupMs: round(ref.s.startedMs), idleRssAtStart: treeStats(ref.s.pid) };
  await warmup(ref.s);
  result.rssAfterWarmup = treeStats(ref.s.pid);
  for (const sc of scenarios) {
    const t = now();
    log(` ${sc}`);
    try {
      switch (sc) {
        case "latency": result.latency = await latency(ref.s); break;
        case "steps": result.steps = await steps(ref.s); break;
        case "approval": result.approval = await approval(ref.s); break;
        case "cancel": result.cancel = await cancel(ref.s); break;
        case "steer": result.steer = await steer(ref.s); break;
        case "reconnect": result.reconnect = await reconnect(ref.s); break;
        case "throughput": result.throughput = await throughput(ref.s); break;
        case "crash": result.crash = await crash(cfg, ref); break;
        case "checker": result.checker = await checker(ref.s, cfg); break;
        default: throw new Error(`unknown scenario ${sc}`);
      }
    } catch (e) {
      errors.push(`${sc}: ${e}`);
      log(`  ${sc} failed: ${e}`);
    }
    log(`  ${sc} took ${round((now() - t) / 1000, 1)} s`);
  }
  result.errors = errors;
  await stopServer(ref.s);
  const file = join(resultsDir, `${name}${QUICK ? ".quick" : ""}.json`);
  const prev = existsSync(file) && scenarios.length < ALL_SCENARIOS.length ? JSON.parse(readFileSync(file, "utf8")) : {};
  writeFileSync(file, JSON.stringify({ ...prev, ...result }, null, 2) + "\n");
  log(`wrote ${file}`);
}
process.exit(0);
