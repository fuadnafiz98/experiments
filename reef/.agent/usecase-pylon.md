# Pylon use case
- Story read: tenant = namespace; 50k+ ns, 600M+ docs, p90 24 ms; reindex jobs, embedding upgrades, clustering, planned FTS + multi-query.
- Script benchmarks/use_cases/pylon.py works at scale 0.05 (30 tenants, 2,385 docs): 25 KB per doc in format 1.
- Next: scale 0.6 default format, scale 1 with REEF_BODY_FORMAT=2, restart cold, idle namespaces, ops probes (keys, backup).
- main run scale 0.6 default format started; small run finding: throughput falls with >4 clients, 429s at 32 clients (A112)
- main scale 0.6 so far: load 28,627 docs at 1070/s, 705 MB; fresh write p50 10 ms, found 16.8 ms; warm agent p50 8.1 p90 11.9 p99 15.8; recall 1.0, no foreign rows.
- ops probes (963-doc tenant): CMEK namespace scans, 103 ms vs 10 ms (A171); managed embed model 400; rerank zerank-2 400; key prefix pylon-org1 also opens pylon-org10; key change needs restart (A2); no process memory metric, no per-tenant metrics; copy into existing ns refused; backup file mode 0644 without umask.
- main scale 0.6 complete (scratch main.err): throughput 1 client 112/s, 8 clients 61/s, separate client processes: 105/s at 2, 57/s at 8, 26 ms CPU per query at 8 vs 12 at 2. 429 after SDK retries at 32 clients (9 of 1280). idle: 3000 namespaces, 73 KB each with 3 docs, no slowdown.
- Next: cold after restart with fadvise, REEF_MAX_CONCURRENT_QUERIES=2 trial, online backup, new compact script check, delete db.
- all done; databases deleted, server stopped
