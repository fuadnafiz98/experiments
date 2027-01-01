# Blood Sync

An experimental durable room log, offline browser SDK and load lab. Read the [agent handoff](HANDOFF.md) for measurements and work assignments. This is a local pilot. Do not expose the demo or the synthetic relay to customer traffic.

![Pixelroom Studio](studio.png)

The [fan-out edge](sync/adapters/lab/edge/INSTANCE.md) serves 10,000 connections under 100 ms p95 on one core over loopback, and at about 100 ms or less with a simulated 20 ms internet round trip. The [live wall](live-wall/README.md) shows it with hundreds of interactive screens.

![Live wall with 512 interactive screens above server CPU, memory and throughput](live-wall/wall.png)

On a rented server with 1 vCPU and 1 GB it [carried 10,000 simulated people](sync/adapters/lab/edge/INSTANCE.md#a-real-small-server). An optional [mode without saving](sync/adapters/lab/edge/INSTANCE.md#without-saving) runs as one small process.

[Async](ASYNC.md) compares Blood's tasks with Go and Rust, and shows how storage and connection setup run beside delivery.
[Blood against Rust](sync/adapters/lab/game/README.md) races the same multiplayer game server in both languages. Against safe Rust, both tuned, Blood is level in the game itself and 1 to 2% behind as a whole server.
[Comparison](COMPARISON.md) sets Blood Sync beside other sync systems, by features and by local measurements.

## Start locally

Use Linux x86-64, Node 24, npm and OpenSSL. The checked-in native Blood worker uses glibc. Verify it before use. From the repository root run

```sh
cd blood-sync
(cd sync/adapters && sha256sum -c lab/native.sha256 && npm ci)
(cd loadkit && npm ci)
(cd pixelroom && npm ci && npm run build && npm start)
```

Open [Studio](http://127.0.0.1:3000/studio.html?room=trial&mode=notes) in two tabs. The demo uses temporary local identities. For other workflows see [examples](START-HERE.md), [storage](sync/README.md), [service](sync/adapters/service/README.md), [browser](browser/README.md), [React](browser/REACT.md) and [LoadKit](loadkit/README.md).

The standalone CI example lives in `sync/adapters/lab/standalone-workflow.yml.example`. It assumes this project is the repository root. No repository-wide workflow was installed. The imported Studio retains its existing Made of Jelly components. Consult the repository AGENTS.md before changing the interface.
