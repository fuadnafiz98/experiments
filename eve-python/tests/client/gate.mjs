// eve's own TypeScript client against an eve-python server (the phase-1 gate).
// EVE_CLIENT_MODULE is the path to eve's `dist/src/client/index.js` (eve 1.11).
// Usage: node gate.mjs http://127.0.0.1:PORT   (server running EVE_MODEL=scripted)
const { Client } = await import(process.env.EVE_CLIENT_MODULE);
const assert = (ok, what) => { if (!ok) { console.error("FAIL", what); process.exit(1); } };
const client = new Client({ baseUrl: process.argv[2] });

const health = await client.health();
assert(health.ok && health.status === "ready", "health");
const info = await client.info();
assert(info.kind === "eve-agent-info" && info.agent.name === "weather", "info");

const { session, delivery } = await client.sessions.create({ message: "Weather in Oslo?" });
const types = [];
for await (const ev of delivery.stream()) types.push(ev.type);
assert(types[0] === "session.started" && types.includes("call.settled")
       && types.includes("content.delta") && types.at(-1) === "delivery.settled", "stream");
const r1 = await delivery.result();
assert(r1.status === "completed" && r1.reply === "It is 4 degrees and clear in Oslo.", "result 1");

// a second turn resumes the stream at the client's cursor
const r2 = await (await session.send("And tomorrow?")).result();
assert(r2.status === "completed" && r2.reply?.includes("Oslo"), "result 2");

const snap = await session.snapshot();
assert(Array.isArray(snap.events) && snap.events.length > 0, "snapshot");
const c = await session.cancel();
assert(typeof c.deliveryId === "string", "cancel");

// a fresh client attached at position 0 replays the whole session
const replay = [];
for await (const ev of client.sessions.attach(session.id).stream({ follow: false })) replay.push(ev);
assert(replay.length === snap.events.length || replay.length > types.length, "replay");
console.log("ok", JSON.stringify({ events: replay.length }));
