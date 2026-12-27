# HTTP compatibility measurements at b0f1ad8

The first checkpoint records loopback measurements from Reef, the declared SDK surface, and the scripts that collect them. No hosted account was used. The pinned runner reported `489 cases, 0 not as recorded, 0 pending`. A case can describe a known gap. A shared case can cover several map entries with different strengths of evidence.

* `http-*.jsonl` and `sdk-*.jsonl` contain the Uvicorn replays. Join each id and step number to the case under ../../compatibility/cases. Responses are shortened, credentials and operation tokens omitted. The second pass uses the Python SDK request interface for JSON and the typed methods for SDK cases. Malformed or pre-serialized bodies use HTTP.
* `wire.ndjson`, `sdk.ndjson`, and `typescript.json` contain independent requests on port 8900. Each pass starts with a new database.
* `providers.jsonl` adds a local model double to measure forwarding and parsing. The double uses character counts and word matches. It cannot measure inference quality.
* `declarations.tsv` inventories declarations from Python 3.5.1 and TypeScript 2.16.0. It includes some support types used by the public clients. Declaration counts measure source coverage only.
