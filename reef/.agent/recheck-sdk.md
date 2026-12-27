# recheck-sdk log
PyPI: 3.5.1 exists (npm still 2.16.0); its difference from 3.5.0 is only the repr of models and extra fields with aliases: no new resource, method or parameter.
K1 to K15 replayed through the SDK: no status differs from the map. Observation: num_shards 1 is accepted and metadata then has no sharding.
K16 to K34 replayed: no status differs from the map (K26, K28, K29, K32 still partial). Strict response validation must be set on a client with default_namespace, because client.namespace() drops the option.
K35 to K43 replayed: no status differs so far.
K42 to K50 replayed: no status differs. Responses of query and multi_query are valid against the SDK models once the client's own timing fields are set.
K51 to K59 replayed: no status differs, two details being checked (ann {late_interaction} without any metric; Tamil stemming pair).
K60, K62 to K64 replayed: no status differs. New-row candidates probed (extra_* options, per-request timeout, telemetry headers, client performance, raw_rows, custom headers). TypeScript rows K65 to K80 next, then K61 on a second server with a write limit.
K61 and K65 to K80 replayed: all 80 K rows done, no status differs from the map.
New: flat number list as a vector column is refused over HTTP (the Python SDK hides this by sending base64); so is a packed column for a vector attribute not named `vector`.
Finished; server and model stub stopped.
