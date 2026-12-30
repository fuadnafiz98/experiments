# Pixelroom Studio · Blood Sync

## Run the examples

On Linux x86-64 with glibc, Node 24 and OpenSSL, unzip the archive and run from its root.

```sh
node pixelroom/server.mjs
```

Open http://127.0.0.1:3000 in two different browser profiles. The archive includes a prebuilt local SQLite worker, browser assets and the Node modules needed to run the demo. No cloud account is required. The server defaults to loopback. Guest identity and room state persist in pixelroom/.data.

| Example | URL | Try it |
| --- | --- | --- |
| Canvas and chat | http://127.0.0.1:3000/ | Draw in one window and watch the live cursor in the other. Send a message and react to it. |
| Field notes | http://127.0.0.1:3000/studio.html?mode=notes | Pause sync in one window. Type in the same paragraph in both. Resume and compare the merged text. |
| Meadow rush | http://127.0.0.1:3000/studio.html?mode=meadow | Plant a flower on an empty plot. First committed claim wins. Sparkling plots earn three points. Share a fresh match link after the garden fills. |

The Pixelroom menu in the canvas header switches examples. The room parameter is preserved. Each example uses a separate history. Notes loads Yjs on demand and records incremental plain-text updates. Each new device still needs the durable log on its first visit. The chat initially renders the latest 60 messages and keeps the full history in IndexedDB. Presence renders at most 16 active canvas pointers per animation frame.

## Rebuild and run tests

The runtime bundle omits development dependencies. To change the UI or run the tests, install them first. On a different platform rebuild the Blood worker using sync/adapters/README.md and your local toolchain. `env.sh` expects Blood in `~/.blood` and SQLite in `~/.cache/blood-sqlite`.

```sh
npm ci --prefix sync/adapters
npm ci --prefix pixelroom
npm run build --prefix pixelroom
npm test --prefix sync/adapters
bash sync/adapters/service/check.sh
cd pixelroom
npm test
node studio-test.mjs
node studio-video.mjs .
```

The Chromium tests use /usr/bin/chromium. Recording requires ffmpeg. The separate live.mjs script records two browsers drawing, chatting and reacting. The studio video uses timed browser screenshots with explanatory captions. Playback timing is edited. Use the JSON measurements for elapsed times.

## Verification

Three independent bursts reuse the same 500 signed guest identities. Each burst connects 500 WebSocket writers, prepares all payloads and issues all writes in a single loop. One additional browser verifies every chat ID, author and body in IndexedDB, each unique same-position document insertion in the editor, or each flower's team and position in the rendered game. The two-profile offline example is separate.

| Browser verification from dispatch | 4 KiB pages | Adaptive pages up to 16 KiB |
| --- | ---: | ---: |
| 500 messages | 3.935 s | 1.091 s |
| 500 simultaneous journal inserts | 1.114 s | 0.878 s |
| 500 unique game plots | 1.652 s | 1.120 s |

Each column represents one local run with recording active. All 1,500 writes received distinct receipts within their respective rooms per run. See pixelroom/comparison for raw measurements. This test does not measure convergence of 500 browser replicas, mobile network performance, sustained CPU or memory use. For independent full-log replay run sync/adapters/service/burst.mjs. LoadKit includes distributed workload definitions.

## Production limits

Use synthetic data in a controlled environment. The examples have signed guest cookies and link-based rooms. They lack production enrollment, document-level moderation, and competitive anti-cheat. The CRDT input checks constrain plain-text updates but cannot establish full semantic safety for untrusted peers. There is no automatic browser history compaction. Large or prolonged sessions need further memory and quota tests. Local worker supervision handles child failure only. Host loss, multi-host failover, external snapshot recovery, deployment-specific monitoring and long-duration distributed testing remain open. See sync/PRODUCTION.md and sync/adapters/service/README.md for release gates.

## Reliability suite

See sync/adapters/lab/README.md for the seeded actor simulator, mutation, fuzz, process crash, document and stress campaigns. Start with `cd sync/adapters && npm run test:reliability`. The rapid checks use only disposable local files and workers. Run `npm run test:mutate` for the targeted mutation suite. Test results are included in sync/adapters/lab/results.

## Scaling and fault testing update

Open sync/adapters/lab/results/scorecard.html for the latest comparison and sync/adapters/lab/README.md for reproduction instructions. REPORT.md describes the earlier reliability campaign. The current run includes shared WebSocket handlers, adaptive broadcast scheduling, a virtual clock for the gateway and Chromium, a reducer for failing cases, a dual-primary database drill, a read-only cluster observer, and a native-storage million-identity workload. The Linux service template uses two glibc allocation arenas. The three tuned runs measured p95 from 651 to 1,070 ms and sampled peak gateway RSS from 639.5 to 646.9 MiB. Keep deployment limited to controlled tests.

The full archive includes the GitHub Actions workflow and dependencies for the local test driver. No workflow was activated remotely. Development builds require npm ci in the relevant package. Chromium and PostgreSQL executables are external prerequisites for browser and database drills.
