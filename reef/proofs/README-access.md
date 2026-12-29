# Keys, roles and prefixes

[Access.lean](Access.lean) models [reef/access.py](../reef/access.py): how the keys load, how a request finds its grant, and whether the grant covers the method, the path and the namespaces that the body names. It also has a table of the 24 endpoints, saying which change stored state and which answer with stored content. [refine_access.py](../scripts/refine_access.py) compares the model with the code and with a running server.

## Commands

Run these from `reef/` with Lean 4.8.0 on the path.

```sh
lean -DwarningAsError=true proofs/Access.lean
OPENBLAS_NUM_THREADS=1 python -m scripts.refine_access
REEF_ACCESS_SEED=2 REEF_ACCESS_CONFIGURATIONS=2000 REEF_ACCESS_SERVERS=40 python -m scripts.refine_access
```

`LEAN` names another Lean binary. The comparison takes half a minute to two minutes with its defaults and returns 1 on a difference.

## What the theorems say

| Theorem | Meaning |
| --- | --- |
| `target_is_routed_namespace` | The namespace that the access check reads from a path is the one in the path that the router serves |
| `allowed_needs_a_configured_key` | Without a configured key a request reaches only `/healthz` |
| `read_only_key_never_mutates` | A key without `write` and `admin` is refused by every endpoint that writes, deletes, or changes schema, index or metadata |
| `read_only_methods` | The same for any path below a namespace, known endpoint or not: only GET, HEAD, the POST of the three query routes and the warm hint pass |
| `scoped_key_confined_to_grant` | A key reaches only namespaces that its grant covers: one of its names, or a name that starts with one of its prefixes; for any method and path |
| `names_cover_themselves_only` | A grant with names only covers those names and no longer one, so a key for `tenant-1` does not reach `tenant-10` |
| `copy_source_is_readable` | A copy that passes names a source that the caller may read or that the key given for the source may read; the name checked is the name passed on |
| `branch_source_is_readable_by_caller` | A branch needs the caller's own read access to its source |
| `scoped_key_never_reads_outside_its_grant` | Without a key for the source, no copy or branch reads what the grant of the caller does not cover |
| `source_key_is_removed` | The copy source passed on holds no key and no region |
| `without_read_no_inspecting_write` | Without `read`, a write with a condition, a filter or `return_affected_ids` is refused |
| `without_read_nothing_reveals` | Without `read`, no endpoint that the table lists as answering with stored content passes |
| `schema_change_passes_without_read` | A key with only `write` may still change the schema and the metadata |
| `change_answer_without_read`, `without_read_answers_ignore_storage` | What it gets back is its own request, whatever is stored |
| `listing_is_confined` | A listing shows precisely the names that the grant covers and that start with the prefix asked for |
| `admin_authorizes_everything` | A grant with `admin` on every namespace passes for every method and path |
| `admin_key_is_never_refused` | The same for the admin key of a loaded configuration and whole requests, unless the body names its source wrongly or brings another key for it |
| `authorize_mono`, `decide_mono` | Shorter prefixes, more names or more permissions never turn an allowed request into a refused one |
| `adding_a_grant_never_removes_access` | If a server starts with one more entry anywhere in the access file, it also starts without it, and everything allowed without the entry is allowed with it |
| `read_only_history_changes_nothing` | No sequence of requests with a key without `write` and `admin` changes any namespace |
| `scoped_history_stays_in_its_grant` | No sequence of requests with a scoped key changes a namespace that its grant does not cover |

A copy or branch whose source is not text is invalid (400), like one with a malformed key or region. A source that is text but may not be read is forbidden (403).

The two theorems about sequences assume `Frame`: an endpoint changes at most the namespace in its path, and only if the table says that it changes state. The comparison tests that assumption on the server. It does not prove it. All statements about what endpoints change or show are about the table `Endpoint`, which was written by hand; the requests over HTTP tie it to `api.py`.

Until this model was made, `POST /v1/namespaces/{name}/schema` with the body `{}` showed the whole stored schema to a key with only `write`. `Grant.change_answer` now gives such a key only its own request back, as for metadata.

## What is compared

The default run uses seed 1.

| Comparison | Cases |
| --- | --- |
| `access.load`, valid and malformed access files | 412 |
| `authenticate`, `authorize` and `check_sources`, called directly | 17,400 |
| Requests over HTTP to 12 servers, each with other keys and one key with only `write` | 3,024 |
| `Grant.change_answer` | 1,192 |
| Listings over HTTP | 118 |

The set of routes of the application must equal the table of endpoints, so a new route fails the comparison until the model has it. Each HTTP request also compares every namespace before and after: only the namespace in the path may change, only by an endpoint that may change state, and only with content of the namespaces that the body names. Documents carry a mark of their namespace, and no answer may hold a mark that the model does not allow. Of the requests, 519 succeeded, 382 passed the access checks and failed for another reason, and 174 changed a namespace. The run fails if a kind of decision never occurs, or no change of schema and none of metadata by a key without `read`.

## What is not covered

- Timing of the key comparison, the hash or storage of keys, and the entropy of keys. The minimum length of `REEF_API_KEY` (`admin_key_from_env`) is not modelled.
- Parsing of HTTP, of percent encoding and of JSON. The model starts at the decoded path and the parsed body. It tells apart the JSON values null, false, zero, text and any other. Access files with other fields or with values that are not text are not generated.
- A path that ends in a newline. The router ignores that newline and the access check does not, so a write to such a path below a namespace needs `admin`. The generator makes none.
- Whether an endpoint changes the index of a namespace. The comparison of stored state leaves the index out. The decision on `DELETE /v1/namespaces/{name}/index` is compared.
- Text of error messages, except for the marks, and what counts, status codes or durations tell a key without `read`, such as the number of deleted documents. A key with only `write` learns from `rows_deleted` and `rows_patched` whether an ID exists, and from the error for a value of the wrong type the type of an attribute.
- The warning at start about a prefix that also covers a scope of another grant.
- Metrics, the queue of requests, SQLite, threads and the operating system. Asynchronous copies run to their end within the test client; an access file changed between their start and their end is not modelled.
- The comparison is a test on random cases, not a proof that the Python code equals the model.
