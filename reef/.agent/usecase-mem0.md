# mem0 use case log
- story read; mem0.ai blog blocked by network policy (403), not read
- plan: 800 small tenants + 1 big (120k x 512), body format 2, port 8956
- finding: approx_logical_bytes counts vector JSON text (30174/doc vs 6152 billed at 1536 dims), new vs S152
- adapter mem0ai 2.2.1 TurbopufferDB replayed OK; region+base_url needs {region} placeholder (K63)
load exit 0 18:20:43
- load: 588 docs/s big (931->460), 43 tenants/s, db 1099 MB for 136k x 512 dims
- 1536 dims: default body 46.1 KB/doc on disk, format 2 12.8 KB; logical_bytes 32.5 KB both
- access file: 150k grants -> +8.5 ms per request (linear _lookup on event loop), start 3.5 s, RSS 218 MB; restart per new key (A2)
- timed groups queued: search / mixed (edit,tenants,mixed) / cold
search exit 0 18:38:33
mixed exit 0 18:40:20
cold exit 0 18:40:59
- recall@10 0.997-1.0; hybrid warm project filter p50 344 ms; user 12 ms; edits 0 stale
- MIXED: server collapses: 23 qps at 1 client, 13.6 at 8, 13.2 at 32 (221 x 429). probe+bm25-filtered 193 -> 3291 ms (server log); small tenants 6 -> 166 ms, writes 7 -> 167 ms
- next: isolate (big share, REEF_MAX_CONCURRENT_QUERIES), forget, backup under load, cleanup
iso_small8 exit 1 18:49:18
iso_big1_8 exit 1 18:49:52
iso_cap2 exit 0 18:50:38
iso_cap1 exit 0 18:51:26
iso_small exit 0 19:04:08
iso_big exit 0 19:04:58
iso_backup exit 0 19:05:48
forget exit 0 19:06:44
cleanup exit 1 19:08:19
- done; dbs removed; server got external graceful SIGTERM twice (not a crash)
