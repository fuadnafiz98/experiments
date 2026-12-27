# linear use case log
- Story read. linear.app delta-sync post is blocked by network policy (403) -> only the turbopuffer page describes it.
- Design: benchmarks/use_cases/linear.py, 256 dims, 100 small orgs x 6 tables + 1 enterprise org, 3 sync namespaces.
- Probes (second scratch server): documented embedding model without endpoint -> 400 Unknown embedding model; with stub endpoint works; embed into existing vector column works; patch of embedded source 400 as documented; cohere rerank -> 400; CMEK ARN -> 400 Unconfigured local key; copy to new key works, onto itself 400; branch ok.
- Full run: main.db scale 1, phases load, cold, warm, load_test, features, namespaces. Lock queue is long.
- load+cold done (load.out, cold.out). Finding: permission filter on vector query uses plan candidates (800 of 4000 docs read) -> 6-way fan-out about 1.1 s
- warm done 19:23; candidates path is slow only when queries run in parallel (19 ms alone, 924 ms per 6 at once): GIL convoy suspected; probe p4 tests REEF_MAX_CONCURRENT_QUERIES and switch interval
- load_test done; features next, then restart with REEF_MAX_CONCURRENT_QUERIES=1 for load_test, then namespaces. p4: cap 1 makes filtered parallel fan-out 169 ms instead of 711
- features(cap1) done 19:57; ops probes ok (backup, export/import tenant, scoped key). Waiting for load_test+namespaces with cap 1 (cap1.out)
- All phases done; databases, keys and servers removed. Script 405 lines (over the 350 target). Results returned in the structured answer.
