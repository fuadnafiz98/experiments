# notion
- story read: 10B+ docs, 10M+ ns, 1GB/s / 100k+ writes/s peaks, 100TB+, prewarm on dialog open, consistent reads, 80% cost, >=99.99% uptime. Q&A, research, 3rd-party data search. No latency, qps, dims, ns layout, hybrid given.
- plan: ns per workspace, page-chunks 256d, permissions filters, BM25+ANN RRF
- port 8951 is held by another engineer's delphi.py --phase provider (fake embedder); my smoke load (~22 POSTs) hit it at 18:09. Not touched. Using 8981.
- smoke ok; full run started, out /tmp/claude-0/s/917863154995/scratchpad/usecases/notion/full.json, full.err
- 18:45 timing.lock stuck: held by mem0 Reef pid 26637 (inherited fd). Reported to main, not touched. My full run waits in load.
- 19:00 restarted full run with one lock per phase
- 19:46 main phases done: /tmp/claude-0/s/917863154995/scratchpad/usecases/notion/keep_full.json. 1045 docs/s load; QA 59/s 1 client, 49/s 4, 29/s 16, 429s; next extras2 then upkeep,growth,clean
- 20:00 done. noisy neighbour 13.7->99->434 ms p50; kill -9 0/589 lost; probe recall .988; patch_by_filter 355ms vs 10.5 by id; delete 20k ns 5.9s holding write lock. server stopped, db deleted.
