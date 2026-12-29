# Blood Sync live and offline review

Keep the durable room log. Share equivalent reads, isolate failures by shard and explicitly choose merge semantics per application. The largest measured improvement here came from reducing duplicate work during catch-up.

## 500 clients editing the same pixel

Three runs per build on one machine. Each of 500 separately authenticated TLS WebSockets sent one assignment to pixel 42 in a single loop without sleeps. Dispatch spanned 13–17 ms. After collecting all 500 receipts, all clients started replay from zero together. Every client compared every payload in sequence order against the receipt-derived log, then sent applied for each page. All six runs verified 250,000 deliveries each. For this assignment reducer the highest committed sequence determines the color. The script checks payloads in memory, without rendering or persisting on clients.

| Median across three runs | Original | Shared reads |
|---|---:|---:|
| Dispatch through final verification | 2,022 ms | 730 ms |
| Write receipt p95 from burst start | 129 ms | 133 ms |
| Page replies | 2,000 | 2,000 |
| Storage reads | 2,000 | 34 |
| Overload retries | 1,563 | 0 |
| Node CPU during burst | 2,258 ms | 951 ms |
| Node peak RSS including setup | 285.1 MiB | 185.0 MiB |

Node includes both gateway and generator. SQLite workers and kernel buffers are excluded. Setup is excluded from elapsed time. The baseline uses jittered retries, so the latency difference includes avoided backoff. The small p95 increase needs more trials. This workload favors sharing and says little about clients spread across rooms and cursors. No 3G impairment, browser frame time, disk on each client, WAN, failover or sustained capacity was measured.

## Implemented in gateway.mjs

[Discord](https://discord.com/blog/how-discord-stores-trillions-of-messages) shares concurrent database queries. [Laravel Livewire](https://livewire.laravel.com/docs/3.x/bundling) groups simultaneous UI requests and allows slow components to run separately. Blood groups equivalent replay reads for one event loop turn, up to 64 peers per group. The key includes tenant-scoped room, history generation and exact cursor. A group closes before storage dispatch so later requests cannot join an older snapshot. One reader reserves 65,549 bytes and each follower reserves 1,024 bytes for queue accounting. These are admission weights, not measured allocations. Each socket still has independent authorization, request ID, output limits, page acknowledgment and timeout. This relies on uniform visibility within a room. Include visibility policy in the key before introducing per-user filtering.

Track storeReads, sharedPulls, pulled, overload, slow and queued. Every peer still receives the full page over the wire. Sharing reduces database work but does not reduce bytes per user. Large records can still exhaust output limits. Stress 64 KiB records and slow readers before increasing group size.

## Next experiments in priority order

1. **Weak links and reconnect storms.** The browser reconnects on overload and performs an initial pull before retrying. Keep healthy sockets open on explicit overload, retry the same operation with jitter, and stagger the five-second safety polls. Preserve the original ID and bytes after ambiguous failures. Compare current and candidate clients under 400 ms RTT, 256 kbit/s down, 64 kbit/s up, intermittent loss and 30-second outages. Measure persisted convergence, TLS handshakes, bytes and oldest pending edit. Require zero missing or double-applied writes after restart.
2. **Offline conflicts.** [PowerSync](https://docs.powersync.com/intro/setup-guide) records local mutations for upload. [Replicache](https://doc.replicache.dev/concepts/db-isolation-level) explains why receipts and authoritative state must agree. Keep the existing atomic IndexedDB state, cursor and outbox. The browser currently clears pending items by packet ID alone while the gateway scopes receipts by writer. Bind replayed IDs to a server-attested writer before clearing them. Test two users submitting the same ID and a crash between receipt and page application. Surface permanent rejections for reconciliation without silently discarding edits.
3. **Choose conflicts by data type.** [Linear](https://linear.app/docs/get-the-app) documents the risk of stale offline overwrites. Keep ordered assignment for pixels, append messages with stable IDs, and offer conditional writes for stale forms. Extend the existing server-side [Yjs](https://docs.yjs.dev/api/document-updates) tests into a lazy-loaded browser document adapter with state-vector catch-up. Compare full replay against missing updates after concurrent offline deletes, inserts and compaction. Check equal content and state vectors.
4. **Bound client work.** [Phoenix LiveView](https://phoenix-live-view.hexdocs.pm/1.1.26/Phoenix.LiveView.html) prunes streamed items. Load a bounded initial chat window and page backward on demand. For games, transmit only nearby motion and replace obsolete cursor updates. Never drop durable log entries using the presence policy. Profile frame time and heap after an hour.
5. **Contain worker failures.** [Erlang/OTP supervisors](https://www.erlang.org/doc/system/sup_princ.html) support independent restarts with restart intensity limits. The current service drains on worker failure. Separate shard health, fence the previous owner, verify generation and receipts, then resume only the affected shard. Repeated failures should leave it unavailable. Kill a worker during commit and verify unrelated rooms keep progressing and retried IDs recover exactly one receipt. [Erlang signal ordering](https://www.erlang.org/docs/24/reference_manual/processes.html) alone cannot establish commit order across writers.

## Reproduce

With Node 24, OpenSSL, Blood and SQLite build prerequisites installed, run from sync/adapters.

```sh
npm ci
bash build.sh
cd service
bash check.sh
node burst.mjs
```

The archive includes the baseline gateway under comparison and both raw result sets. For a baseline run, use a separate copy of the tree and replace service/gateway.mjs with comparison/gateway-original.mjs there. Run burst.mjs with the same dependencies. The new regression tests target the updated gateway.
