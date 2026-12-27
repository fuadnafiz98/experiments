# superhuman use case, port 8954
- 18:07 story read: namespace per inbox, 9-10B emails, hundreds of thousands of inboxes, 1->5 years, hybrid multi-query + client LLM rerank, filters timestamp/hasAttachments/sender, strong consistency, warm hint on opening Ask AI, classification + auto-archive, AES-256 at rest, p90 60 ms, recall@10 97%+, 3B migrated in a day, old limits 400 req/s per node, 10k active tenants.
- 18:09 script benchmarks/use_cases/superhuman.py written; scale 0.05 dry run running, waiting on timing.lock mostly
- 18:45 full run started (scratch full.sh, logs full.log, a.json cold1 cold2 enc ten backup .json)
- 19:17 load, fresh+query done, concurrent running
- 19:35 a.json done: single-email writes 99/s alone, 20-23/s beside 4 searching processes (write p50 1.5 s); throughput falls with concurrency 78 q/s@1 -> 38@8 -> 28@32 with 1417 429s; facets on nullable label scan 348 ms; archive 7,764 by sender 3.6 s. DISK nearly full 640 MB; backup step guarded
- 19:51 cold: 5y first 261 ms, hinted 84; encrypted inbox 4,800 mails 1.15 s (scan); delete 5y inbox 18.8 s; next backup, exp.sh (switchinterval), delwait, scoped keys
- 20:20 backup 12 s/510 MB, no effect on queries; switchinterval no real help; my server got SIGTERM from elsewhere at 20:16 (clean stop) -> restarted; lockheld.py + delwait.py queued
- 20:35 DONE. delete of 24k inbox 17.5-18.8 s holds write lock: 4 of 4 writes to other inboxes 503 after 15 s. lock held/1 mail 4.5 ms alone, 15 ms @1 reader, 51 ms @4 readers. format 2: 110 vs 222 MB. prefix grant user-1 opens user-12. databases deleted, server stopped
