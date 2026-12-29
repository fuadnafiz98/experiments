# Compatibility suite

Recorded requests that show how Reef compares with the public turbopuffer documentation. Every case names a row of [the API map](../docs/API-MAP.md), quotes the page it comes from and holds the answer that the page describes. The hosted service is never called.

Run it from the `reef` folder:

```
python -m compatibility.runner                 # replay everything
python -m compatibility.runner W35 F63         # replay some cases
python -m compatibility.runner --allow-pending # tolerate the cases listed as expected after round 1
python -m compatibility.report                 # count cases and API map rows
```

The runner gives each case its own Reef in the same process, on an empty temporary database. It exits with 1 when a case does not behave as recorded. That includes a gap that has been closed: update the case, then the row in the API map. `tests/test_compatibility_suite.py` runs every case as part of the test suite.

## Case format

`manifest.json` lists the files under `cases/` and the ids that are expected to pass only after round 1. A file holds a list of cases:

| Field | Meaning |
| --- | --- |
| `id`, `also_shows` | The API map row, and further rows that the same requests show |
| `area`, `title`, `url` | Where the item is documented |
| `classification` | `done`, `partial` or `missing` |
| `difference` | For a gap: the sentence that says what differs |
| `environment` | Extra server variables |
| `roles` | Key roles by key name. A step picks one with `role`; without it the admin key is used |
| `encryption_key_names` | Names for which the runner makes random encryption keys |
| `model_endpoint` | Starts a local stand-in for an embedding and reranking service, with an optional fixed status, headers, delay in `seconds`, `length` of its vectors and `context` of its models in tokens |
| `steps` | The requests, in order |

A step has `method`, `path`, `headers` and `body`. A body that is a string is sent as it is. `{"$repeat": [part, count]}` repeats a text or list. `{"$rows": [count, row]}` makes numbered rows, with `"$n"` for the number. `{"$fields": [prefix, count, value]}` makes an object with numbered names. `save` keeps a value of the answer for later use as `${name}`. `wait` repeats the request until `expect` holds. `repeat` sends it so many times, with `${n}` for the number in its path.

Two other kinds of step send no request of their own:

* `sdk` calls a method of the official Python SDK, such as `namespace.query` or `client.namespaces`, with `arguments`. `namespace` is its name (default `ns`), `client` holds client options and `async` uses `AsyncTurbopuffer`. The answer is the result; an error gives its status, body and the exception as `raised`. `{"$array": list}` is a NumPy array and `{"$datetime": text}` a datetime.
* `model_requests` answers with the requests that the model endpoint has received.

What the answer must be:

* `expect` must always hold.
* `documented` is what the page says and `observed` is what Reef does today. Only gaps have them.

Each holds a `status` and checks on `headers`, `body` and, for an SDK step, the `requests` that the SDK sent, written as `[path, check, value]`. A path is dotted, and `*` collects a field from every element. The checks are the names in `CHECKS` of `runner.py`.

A case counts as done when `expect` and `documented` hold. Otherwise `observed` must hold, so that a gap cannot change unnoticed either.

## Skipped rows

These rows of the API map have no case. Every other row that can apply to Reef has one. The last line of the table is work still to do, not a limit of the runner.

| Rows | Reason |
| --- | --- |
| K65, K66, K67, K68, K69, K70, K71, K72, K73, K75, K76, K77, K78, K79, K80 | The TypeScript SDK needs Node; the runner calls the Python SDK, whose cases K1 to K64 send the same requests |
| W63, W64, W132, A105, A106 | Needs more than 5,000,000 documents; the smaller limit of `patch_by_filter` has a case |
| W10, A132, A79, A150, A376 | Needs a restart, a crash, or storage or keys that fail; see `tests/test_durability.py`, `tests/test_crash.py` and `tests/test_operability.py` |
| W169, W170, S189, A29, A32, A33, A35 | Seen only while an operation runs; the runner gets its answer after the work of a request has ended. See `tests/test_warm_hint.py` |
| W174, A34 | Needs an hour to pass |
| Q192 | A property of the network connection; the runner calls the server in its own process |
| D27, D189 | Applies only to a copy between regions |
| Q3, Q4, Q193, Q201, Q204, Q206, Q209, Q212, Q213, W89, W204, V42, V78, V95, D3, A96, A97, A98, A109, A110, Q200, Q203, Q215 | Speed or throughput; the answers are the same |
| F98, V26, S49, A171 | A missing index; the answers are right, only slower |
| V5, A114, F106 | Recall above 100,000 vectors, too large for a replay |
| W106, Q18, Q19, Q20, Q98, Q99, Q217, T156, T157, V8, S90, K41, D55, D94, D95, D96, D97, D98, D99, D100, D101, D102, D103, D104, D105, D106, D107, D108, D109, D110, D111, D112, D113, D114, D115, D116, D117, D118, D119, D127, D142, D156, D157, D158, D159, D160, D161, A243, A245, A251, A258 | Needs a real embedding or reranking model |
| W113, W114, K11, D26, A165, A172, A173 | Needs a cloud key service |
| W76, V99, D21, A291 | Needs a second server or organization |
| W109, S184, S238, S245, S246, K29, A82, A83, A85, A113, A254, A278 | Capacity and hardware of the hosted service |
| W6, A101, W122, W123, W194, W200, A50, A64, A129, W196, Q207 | Needs hundreds of megabytes of data, or an indexing backlog that Reef does not have |
| Q95, A69, A71, A72, A73, A74, A112, Q150, V76, S249, A67, A136, A138, A139, A147, A148, A149, Q269 | Needs many requests at the same moment, so the answer depends on timing |
| S140, S141, S226, Q187, W183 | Depends on the moment at which an index, a cache or a bill is ready, which a request cannot fix |
| A19 | Compressed request bodies, which a readable case cannot hold |
| A75, A78 | Needs an unexpected error, or a writer that holds the write lock; see `tests/test_error_answers.py` |
| Q163, Q164, Q165, Q166, Q167, A2, A38, A230, A259, A360, A353 | Part of the dashboard, the connector or a separate download, without a documented request |
| D5, A163, A183, A184, A192, A52, A195, A270, V71, A373, A375 | Storage, placement in shards, encryption at rest or network settings, not visible in an answer |
| A199, A200, A201, A207, A208, A211, A212, A213, A214, A215, A218, A282 | Audit logs, without a documented request |
| T51, A232, A233, A234, A236 | Not released, or without published syntax |
| S196 | Rests on an inference; the page describes this form only for another route |
| W212, W213, W214, W215, W216, W217, W218, Q260, Q261, Q262, Q263, Q264, Q265, Q266, Q267, Q268, Q270, Q271, F113, F114, F115, F116, F117, F118, F119, T161, T162, T163, T164, T165, T166, T167, T168, T169, T170, T171, T172, T173, T174, V102, V104, V105, V106, V107, V108, V109, V110, V112, V113, V114, V117, V118, S258, S259, S260, S261, S262, S263, S264, S265, S266, S267, S268, S269, S270, D186, D187, D188, D190, D192, A368, A369, A370, A372, A377, K83, K85, K86, K87, K88, K89, K90, K91, K92, K93 | Added to the map on 2026-12-27 after a live probe; no case has been written yet |
