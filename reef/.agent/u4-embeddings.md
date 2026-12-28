# U4 lane embeddings

Item: a run with real embeddings. State: done.

## Reproduced
The plan itself says that all data was synthetic and that recall on real embeddings may differ; there was no script, corpus or question set. No product defect was to be fixed, so there is no failing test first.

## Design
- Script phases: corpus, embed, pool, search, scan, words, hook, grow, large. Vectors are cached by the hash of model, dimensions and text; a second `embed` sent 0 texts.
- Labels are a document and a phrase of the passage, so they survive another cut of the text.
- Servers ran from a `git archive` of commit ad39609 in the scratch folder, because other lanes edit product files at the same time. The changes of U4 (body format, audit log, deletes) are NOT in these numbers.
- Copies at 100,001 rows: v + 0.35 (x - y) of random real passages, normalised, seed 7. Synthetic.

## Changed files
- `benchmarks/use_cases/real_embeddings.py` (new)
- `docs/PLAN-USE-CASES.md`, section "Real embeddings" only
- No product file, no existing test.

## Tests run
- `pytest -q tests/test_no_comments.py tests/test_benchmarks.py`: 26 passed. `ruff format --check` and `ruff check` on the script: clean. No test was added for the script itself; its phases were run.

## Measurement
- All tables are in the plan section.
- OpenRouter usage: 0.212891605 USD before, 0.233615065 after: 0.0207 spent of 0.12 allowed. 4,571 texts, 990,183 tokens, 46 requests, p50 726 ms, p99 1,357 ms.
- Load: 4,511 rows 8.1 s, 211 MB; 100,001 rows 139 s, 4,273 MB (default body format of ad39609).
- 360 searches equal with REEF_INDEX=0.
- Runs that do not count: the first `search` was stopped because its REEF_INDEX=0 part held the timing lock for over 90 s (that part is now the separate phase `scan`, run without the lock). The first default and REEF_ANN_EXACT_BELOW=0 runs of `large` were cut by a time limit that also counted the wait for the lock, and all three were repeated. `large` with 64, 128 and all probes did not finish in 88 s because of its filtered half; 64 and 128 were repeated without the filter by a scratch script (not in the repository), `all` was not.

## What is left
- A person should check the labels, at least of the 7 questions that vector search misses.
- 100,001 real passages were not measured. The hook was not tried without REEF_MODEL_PROXY.

## Hand-over (not done here)
- `reef/ann.py`, `_tried`: the trial of the probes asks with stored vectors, and accepts on a mean of 93 %. Real questions lie farther from the passages than passages from each other. Here the mean over questions was 0.97, but one question found 0 of 10. A look at the worst case, or more than 8 % of the clusters by default, is worth considering.
- README, the paragraph on ANN: "faster but approximate" holds only against reading the column from the database. Against the column in memory probing was six times slower (341 against 53 ms). Suggest naming the memory a column needs (rows x dimensions x 4 bytes) and advising to raise REEF_VECTOR_CACHE_BYTES first.
- README, embedding settings: an example for OpenRouter would help: the full address, REEF_EMBED_DIMS=1536 (default 512) and REEF_MODEL_PROXY=env behind a proxy.
- API-MAP, paragraph "Vector recall can fall below 90 %" near the end, mentions real embeddings; it can now point to this section. NEXT.md task 7 asks for 100,000 to 1,000,000 real embeddings: this run answers only a small part of it (4,511 real vectors).
