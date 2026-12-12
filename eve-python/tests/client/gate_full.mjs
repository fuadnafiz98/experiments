// eve's own TypeScript client against eve-python, beyond the basic gate: approvals, steering,
// cancel mid-turn, reconnect mid-stream, and a server kill mid-turn.
// EVE_CLIENT_MODULE is the path to eve's `dist/src/client/index.js` (eve 1.11).
//
//   node gate_full.mjs URL scenarios      run every scenario that needs one live server
//   node gate_full.mjs URL kill-start     start a long turn; print the session id and the
//                                         stream index once output streams, then wait
//   node gate_full.mjs URL kill-finish ID INDEX
//                                         after a restart: resume the stream at INDEX and
//                                         wait for the turn to settle
//
// The server runs the agent in tests/client/agent (a rule-based scripted model).
const { Client } = await import(process.env.EVE_CLIENT_MODULE);
const [base, mode, ...rest] = process.argv.slice(2);
const client = new Client({ baseUrl: base });
const fail = (what, detail) => {
  console.error("FAIL", what, detail === undefined ? "" : JSON.stringify(detail));
  process.exit(1);
};
const check = (ok, what, detail) => ok || fail(what, detail);
const collect = async (iterable) => {
  const out = [];
  for await (const ev of iterable) out.push(ev);
  return out;
};
const interactionIdOf = (result) => {
  const first = result.interactions?.[0];
  return first?.interactionId ?? first?.id;
};

async function approvals() {
  const { session, delivery } = await client.sessions.create({ message: "delete /tmp/x" });
  const paused = await delivery.result();
  const iid = interactionIdOf(paused);
  check(iid !== undefined, "approval: an open interaction", paused);
  const done = await (await session.respond([{ interactionId: iid, optionId: "approve" }])).result();
  check(done.status === "completed" && done.reply === "Done.", "approval: approved", done);
  const events = await collect(client.sessions.attach(session.id).stream({ follow: false }));
  const settled = events.filter((e) => e.type === "call.settled");
  check(settled.length === 1 && settled[0].data.outcome === "completed", "approval: ran", settled);

  const second = await (await session.send("delete /tmp/y")).result();
  const iid2 = interactionIdOf(second);
  const denied = await (await session.respond([{ interactionId: iid2, optionId: "deny" }])).result();
  check(denied.status === "completed", "approval: denied turn completes", denied);
  const all = await collect(client.sessions.attach(session.id).stream({ follow: false }));
  const outcomes = all.filter((e) => e.type === "call.settled").map((e) => e.data.outcome);
  check(outcomes.length === 2 && outcomes[1] !== "completed", "approval: denied call", outcomes);
}

async function steering() {
  const { session, delivery } = await client.sessions.create({ message: "slow one" });
  await new Promise((r) => setTimeout(r, 300));
  await session.send("and two");
  const result = await delivery.result();
  const events = await collect(client.sessions.attach(session.id).stream({ follow: false }));
  const turns = events.filter((e) => e.type === "turn.started").length;
  const replies = events.filter((e) => e.type === "content.completed").map((e) => e.data.value);
  check(turns === 1, "steering: one turn", { turns, replies });
  check(replies.at(-1) === "Heard: slow one | and two", "steering: both messages", replies);
  check(result.status === "completed", "steering: completed", result);
}

async function cancelMidTurn() {
  const { session, delivery } = await client.sessions.create({ message: "talk" });
  let deltas = 0;
  for await (const ev of delivery.stream()) {
    if (ev.type === "content.delta" && ++deltas === 5) await session.cancel();
  }
  const result = await delivery.result();
  check(result.status === "cancelled", "cancel: status", result);
  const events = await collect(client.sessions.attach(session.id).stream({ follow: false }));
  const turn = events.find((e) => e.type === "turn.settled");
  check(turn?.data.outcome === "cancelled", "cancel: turn outcome", turn);
  const next = await (await session.send("after")).result();
  // eve drops the cancelled turn's partial reply from history, so the model sees both messages.
  check(next.status === "completed" && next.reply?.endsWith("after"), "cancel: next turn", next);
}

async function reconnect() {
  const { session, delivery } = await client.sessions.create({ message: "talk" });
  const head = [];
  for await (const ev of session.stream()) {
    head.push(ev);
    if (head.length === 20) break;
  }
  // The cursor counts stored records, not events: resume where this handle stopped.
  const cursor = session.state.streamIndex;
  await delivery.result();
  const resumed = await collect(
    client.sessions.attach(session.id, { streamIndex: cursor }).stream({ follow: false }),
  );
  const full = await collect(client.sessions.attach(session.id).stream({ follow: false }));
  const key = (e) => JSON.stringify([e.type, e.data]);
  check(full.length === head.length + resumed.length, "reconnect: no gap or overlap", {
    full: full.length,
    head: head.length,
    resumed: resumed.length,
  });
  check(
    [...head, ...resumed].map(key).join("\n") === full.map(key).join("\n"),
    "reconnect: same events",
  );
}

if (mode === "scenarios") {
  for (const [name, run] of Object.entries({ approvals, steering, cancelMidTurn, reconnect })) {
    const t0 = Date.now();
    await run();
    console.log("ok", name, `${Date.now() - t0}ms`);
  }
} else if (mode === "kill-start") {
  const { session } = await client.sessions.create({ message: "talk" });
  let seen = 0;
  for await (const ev of session.stream()) {
    if (ev.type === "content.delta" && ++seen > 5) break;
  }
  console.log(JSON.stringify({ index: session.state.streamIndex, sessionId: session.id }));
  await new Promise(() => {});
} else if (mode === "kill-finish") {
  const [sessionId, index] = rest;
  const session = client.sessions.attach(sessionId, { streamIndex: Number(index) });
  const tail = [];
  for await (const ev of session.stream()) {
    tail.push(ev);
    if (ev.type === "turn.settled") break;
  }
  const full = await collect(client.sessions.attach(sessionId).stream({ follow: false }));
  check(full.length >= Number(index) + tail.length, "kill: resumed after the cursor", {
    full: full.length,
    index,
    tail: tail.length,
  });
  const turns = full.filter((e) => e.type === "turn.settled");
  check(turns.length === 1 && turns[0].data.outcome === "completed", "kill: turn completed", turns);
  const runs = full.filter((e) => e.type === "model.settled").map((e) => e.data.outcome);
  check(
    runs.length === 2 && runs.includes("interrupted") && runs.includes("completed"),
    "kill: the killed run settles interrupted and a new run completes",
    runs,
  );
  console.log("ok kill", JSON.stringify({ events: full.length, runs }));
} else {
  fail("usage", process.argv);
}
