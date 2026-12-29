# Room synchronization in Blood

A SQLite-backed room log with atomic batch writes, replay-safe receipts, and byte-bounded binary pages.

**Pre-production.** See the [release plan](PRODUCTION.md) and [operating guide](RECOVERY.md). For the authenticated TLS gateway, offline client and replicated adapter see the [service runbook](adapters/service/README.md) and [interactive test report](adapters/service/report.html). The older socket demo is a fixed benchmark fixture.

Build with Blood 0.0.23, Clang 19 and SQLite 3.55.0. File-backed stores now require a runtime with the upstream WAL-reset fix. Run `blood test store_tests.blood` from this package. In a separate package in the same Blood workspace, declare `Dep { name: "sync", source: .Path { path: "../sync" }, allow_ffi: true }`, using the relative path that matches the checkout. The application entry point must provide `sync.Sql`. Each connection must have one owner at a time. Open a separate connection for each concurrent worker.

```blood
provide { sync.Sql } {
    let store = sync.Store.open("rooms.db")?
    defer sync.Store.close(move store)
    let room: Vec<u8> = [42]
    let request_id: Vec<u8> = [8, 24, 91]
    let changes: Vec<Vec<u8>> = [[0, 17, 255]]
    let receipt = store.push(room, request_id, .Some(0), changes)?
    let page = store.pull(room, 0, 8192)?
    let decoded = sync.decode_page(page.wire, 0)?
    assert receipt.last == decoded.next
}
```

The example bootstraps a disposable store and assumes an empty room. For a provisioned service, pin the 16-byte value from `store.generation()?` externally and use `Store.open_bound(path, expected_generation)?`. This opens an existing file without creating a replacement. Keep generation checks in the transport too. In the service, load the client's last applied cursor before pulling.

For application load tests, see the [LoadKit guide](../loadkit/README.md) and [offline run explorer](../loadkit/report.html).

## Push

Room identifiers and request identifiers are opaque 1–128 byte strings. Request identifiers are scoped to a room. Make them unique across the room's writers. A push contains 1–256 ordered deltas. A delta can hold up to 65,536 bytes, including zero bytes for an empty delta. The full batch can hold up to 1,048,576 payload bytes. Store data on a local disk. The connection checks WAL journaling and full synchronization for file-backed commits. The explicit :memory: test store is volatile.

`push(room, request_id, expected_head, deltas)` commits the deltas and their receipt in a single transaction. A successful response gives the inclusive sequence range in `first` and `last`. On an empty room, the first sequence is 1. `.Some(head)` makes a new push conditional. `StaleHead(actual)` reports the current sequence when the condition fails. Use `.None` for operations that can append at any sequence.

A retry with the same room, request ID, and byte-identical ordered deltas returns its original receipt with `replayed` set. The stored receipt takes precedence over the retry's expected head. Reusing an ID with different bytes, batch length, or order returns `Conflict`. If a response was lost, retry the same ID and bytes. A new accepted operation must have its own ID.

## Pull

`pull(room, after, byte_budget)` returns a page from one database snapshot. Start with `after = 0` and persist `next` only after applying the page. `head` identifies the latest available sequence in that snapshot. `more` is true if the snapshot contains later deltas. `CursorAhead(head)` means the cursor is invalid for this history. A room with no commits has head 0.

Pages now stop after 4,096 records even if more bytes would fit. Always check `more`. Prefer `decode_page_bounded(wire, after, PAGE_RECORD_LIMIT)?` to cap allocations for tiny records. Earlier senders may pack more items, so negotiate the limit or request pages of at most 4,096 bytes when compatible with the record size. The legacy decoder retains its original behavior.

The byte budget includes the entire frame and can be at most 1,048,576 bytes. `BudgetTooSmall(required)` reports the minimum needed for the next whole record, or the header when already caught up. Increase the budget and retry at the same cursor. A budget of 65,549 bytes can always fit the header and one maximum-size record.

Version 1 uses a byte with value 1, followed by the snapshot head as canonical unsigned LEB128. The remaining bytes are consecutive records, each with a canonical unsigned LEB128 byte length and that many opaque bytes. A record's sequence is the requested `after` plus its one-based position in the page. The next cursor is `after + record_count`. The value `more` is equivalent to `next < head`. A caught-up response contains only the version and head. Keep the requested cursor alongside the response to call `decode_page`. For example, after cursor 0 with snapshot head 2 and changes `[0,255]` and `[]`, the frame is `01 02 02 00 ff 00` in hexadecimal.

`Storage(code)` carries an SQLite result code. The busy timeout is five seconds. The embedding service owns authorization, transport, backups, history retention and restore epochs.

See [Sync under packet loss](DESIGN.md) for client integration and the separate transient lane for game state and presence.

See [Measurements](MEASUREMENTS.md) for workspace setup, release tests, crash recovery and slow-link results.

## Grouped writes

Use `store.push_group(room, keys, deltas)` to share a SQLite transaction across unconditional single-delta requests. Pair each key with its delta at the same index. The limits on count and combined bytes match push. Every request has its own receipt and can be retried alone, in a different group, or with push. Results are returned in input order after COMMIT. Repeated identical keys reuse the receipt. Any invalid request or conflicting reuse aborts the whole group. Keep conditional writes on push. Isolate untrusted callers and handle a rejected group by separating conflicting requests before retrying. For an example see the load lab's group.blood.in.

See [live sync adapters](adapters/README.md) for spatial filtering, adaptive frames, client prediction, Yjs documents, sharded Blood workers and incremental S3 transfers.
