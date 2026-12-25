# Reef with the newest SDKs

25 December 2026, Reef commit `a65c5c5`, Python 3.12, Node 22.23.5, uvicorn 0.52.1. Task 3 of [NEXT.md](../../../NEXT.md).

**Result.** Reef works with the newest SDKs. The runs found two differences from what the SDKs state, and both now have a row in [COMPATIBILITY.md](../../../../COMPATIBILITY.md). A request after 30 seconds of idling succeeds with both SDKs, even without a change to the server.

| SDK | Checked so far | Newest | Pinned now |
| --- | --- | --- | --- |
| Python `turbopuffer` | 3.2.2 | 3.5.1 | 3.5.0 |
| TypeScript `@turbopuffer/turbopuffer` | 2.14.0 | 2.16.0 | 2.16.0 |

## SDK comparisons

`python -m scripts.compat <blowfish checkout>` and `python -m scripts.compat_node <blowfish checkout>`, Blowfish `937ca88`.

| SDK | Fixtures | Models (two runs) | Retries |
| --- | --- | --- | --- |
| Python 3.2.2 | 121 of 121 | 7 of 7, 7 of 7 | 4 of 4 |
| Python 3.5.0 | 121 of 121 | 7 of 7, 7 of 7 | 4 of 4 |
| Python 3.5.1, harness unchanged | not reached | 5 of 7, then the run stops | not reached |
| Python 3.5.1, harness adapted | 121 of 121 | 7 of 7, 7 of 7 | 4 of 4 |
| TypeScript 2.16.0 | both smoke tests pass | | |

**Why Python is pinned to 3.5.0.** The failure with 3.5.1 (`KeyError: 'schema'`) is in the harness. Up to 3.5.0, `NamespaceMetadata.model_dump()` printed the schema twice, as `schema_` and as `schema`. 3.5.1 prints only `schema_`. The harness reads `schema`, and two recorded fixtures (`metadata`, `m7_schema`) expect both. The adapted harness was a scratch copy that added the second name again; nothing else was changed. An application that reads `model_dump()["schema"]` breaks in the same way, with any server. `metadata().schema_` and `model_dump(by_alias=True)["schema"]` work in both versions.

To pin 3.5.1, the Blowfish harness and its two fixtures must change first.

`scripts/compat_node.py` now installs the version it names over the one in Blowfish's lockfile, which still says 2.14.0. The lockfile therefore no longer fixes the checksum of the SDK package.

## Requests the old SDKs could not send

A script per SDK sent the additions of the changelogs since the old versions, without retries.

| SDK | Passed | Failed |
| --- | --- | --- |
| Python 3.5.1 | 40 | 3 |
| TypeScript 2.16.0 | 31 | 3 |

The first runs had more failures (8 and 4). The extra ones were mistakes in the scripts: reading groups as objects, leaving out a required vector, and a Chinese search word that the tokenizer does not split off. They were corrected and both scripts were run again.

What passed with both, unless noted:

* `order_by` gives the same rows as `rank_by` for an attribute, two attributes, `ANN` and `BM25`. It also works in multi-queries and `explain_query`. Both fields together give 422. Python also covered `kNN`, RRF and the asynchronous client.
* All eight aggregate functions, with arithmetic, `Least`, `Greatest`, `Cast` and `DatePart` inside, and `group_by` with date expressions and `ForEachUnique`. `DateTrunc` inside an aggregate was sent from Python only, and its answer printed, not compared.
* Vectors that the SDKs now send as base64: typed arrays (TypeScript), NumPy arrays, integers and tuples (Python). Generators and sets in bodies (Python).
* `last_write_at`, and `progress_percent` of a running copy of 20,000 documents (0 to 99).
* The tokenizers `whitespace`, `smartcn`, `kuromoji` and `nori`, one search each (Python).

The three failures are the same in both SDKs and come from two differences:

1. **Deleting a namespace that does not exist** gives 200 `{"status":"OK"}`. The public documentation and both SDKs state 404.
2. **Reading base64 vectors of type `f16` and `i8`** (two failures). Reef sends float32 for every type, as the public query documentation says. The comments in both SDKs say the bytes have the vector's own type. `decode_vector(value, "i8")` therefore returns wrong numbers, without an error. Without a type, the helper is right for Reef. With `REEF_LEGACY_I8=1` the `i8` case passes and `f16` still fails. The documentation and the SDKs contradict each other, and only a request to the hosted service can say which is right.

## Examples

`examples/search.py`, the README's constructor example, its model example and its `curl` example ran against a server on port 8787, with Python SDK 3.5.1 where an SDK is used. The server was started with the README's command plus the option below. All worked. The container was not started.

## Idle connections

One client, no retries: a write, a pause, another write. "New" means the client had to open a second connection.

| Server | Pause | Python 3.5.1 | TypeScript 2.16.0 |
| --- | --- | --- | --- |
| Default (closes after 5 s) | 30 s and 58 s | succeeds, new | succeeds, new |
| `--timeout-keep-alive 75` | 30 s and 58 s | succeeds, same | succeeds, same |

The remaining risk is a request sent at the very moment the server closes the connection. 200 TypeScript clients whose second request came within 20 ms of the 5-second limit had no failure. So the cut requests that Shoal saw were not reproduced here either, and this option is a precaution, not a proven fix.

**README changed, image not changed.** `--timeout-keep-alive 75` is now in the README's direct start command. It is not in the `Dockerfile`, because the image also sets `--limit-concurrency 64`, and that limit counts idle connections:

| Server with `--limit-concurrency 64`, 63 idle connections held open | A new connection gets an answer other than 503 |
| --- | --- |
| Default (5 s) | after 5.0 s |
| `--timeout-keep-alive 75` | after 75.2 s |

During that time the container's health check would also get 503, and three failures at 10-second intervals mark it unhealthy. In two bursts through the SDKs (64 Python threads, 80 TypeScript requests) the connections left over did not reach the limit: new connections were answered from the first check, one second later, for 80 seconds, with either setting. To add the option to the image, raise `--limit-concurrency` with it, which also needs a look at memory and `pids_limit`. `compose.yaml` has no start command and needs no change.

## Not done

* No request went to the hosted service.
* `scripts/README.md` still names TypeScript SDK 2.14.0 and Blowfish's lockfile.
* The regression suite was not run with Python SDK 3.5.0. No test imports the SDK.
