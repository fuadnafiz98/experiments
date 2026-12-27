# usecase delphi progress
- story read; design: 3 meta indexes + long tail of minds, native bge-m3 1024 via stand-in provider; port 8950, provider 8951
- cleanup:
{"phase":"cleanup","scale":1.0,"deleted":143,"per_s":146,"errors":{},"server":["reef_vector_cache_bytes19725396","reef_database_bytes233472","reef_wal_bytes7815672"]}
- load:

- cleanup:
{"phase":"cleanup","scale":1.0,"deleted":1,"per_s":0,"errors":{},"server":["reef_vector_cache_bytes19725396","reef_database_bytes453148672","reef_wal_bytes0"]}
- load:

- load:
{"phase":"load","scale":1.0,"content_docs_per_s":493,"minds":1000,"median_docs":5.0,"share_up_to_10":0.75,"mind_docs":48289,"native_docs_per_s":479,"mind_write_ms":{"p50":191.2,"p95":1382.4,"p99":2020.6,"n":300},"tiny_namespaces_per_s":65,"errors":{},"server":["reef_vector_cache_bytes19977156","reef_database_bytes1450700800","reef_wal_bytes0"]}
- load done (log above); chain.sh running warm mixed restart cold manage
- warm:
{"phase":"warm","scale":1.0,"plans":{"content":"vector-probe,bm25-stream","people":"vector-exact,bm25-stream","work":"vector-exact,bm25-stream","mind-0":"vector-exact,bm25-stream"},"content":{"p50":355.3,"p95":825.9,"p99":997.1,"n":60},"people":{"p50":97.9,"p95":133.7,"p99":138.2,"n":60},"work":{"p50":95.4,"p95":132.0,"p99":155.4,"n":60},"ask_stage1":{"p50":392.3,"p95":580.6,"p99":658.0,"n":100},"ask_fan_out":{"p50":74.5,"p95":166.4,"p99":215.6,"n":100},"ask_total":{"p50":470.1,"p95":736.8,"p99":804.3,"n":100},"mind_part":{"p50":71.8,"p95":156.8,"p99":199.8,"n":507},"ask_failed_parts":0,"right_topic_share":0.789,"content_recall_at_10":0.998,"errors":{},"server":["reef_vector_cache_bytes227272144","reef_database_bytes1450713088","reef_wal_bytes0"]}
- finding: content ANN probe ~200ms vs kNN 280 ms at 105k x1024 (warm); people 15k exact 50ms (float64 conversion per query, dot in f32 is 4 ms); BM25 with common words 58ms, topic words 11ms; minds: 65 creates/s; feature checks OK incl coalesced embeds (8 parallel ->1 call)
- mixed:
{"phase":"mixed","scale":1.0,"clients_1":{"qps":7.6,"latency":{"p50":87.4,"p95":300.5,"p99":413.4,"n":114},"errors":{},"write":{"p50":25.4,"p95":44.9,"p99":65.9,"n":64},"found_at_once":"64/64"},"clients_4":{"qps":4.8,"latency":{"p50":236.3,"p95":2522.8,"p99":2930.5,"n":72},"errors":{},"write":{"p50":60.6,"p95":109.4,"p99":132.4,"n":54},"found_at_once":"54/54"},"clients_8":{"qps":4.3,"latency":{"p50":699.1,"p95":5305.8,"p99":7119.0,"n":65},"errors":{"429":5},"write":{"p50":132.6,"p95":251.5,"p99":275.3,"n":30},"found_at_once":"25/25"},"clients_16":{"qps":2.9,"latency":{"p50":1075.3,"p95":10942.1,"p99":11977.3,"n":43},"errors":{"429":134},"write":{"p50":114.6,"p95":218.9,"p99":240.2,"n":18},"found_at_once":"6/6"},"errors":{"429":134},"server":["reef_vector_cache_bytes125880000","reef_database_bytes1451728896","reef_wal_bytes0"]}
- cold:
{"phase":"cold","scale":1.0,"minds_cold":{"p50":10.2,"p95":16.6,"p99":22.9,"n":100},"minds_hinted":{"p50":10.5,"p95":17.1,"p99":23.8,"n":100},"content_first_ms":[229.3,298.9,169.4],"people_first_ms":[242.9,68.5,51.3],"work_first_ms":[207.6,66.3,53.3],"errors":{},"server":["reef_vector_cache_bytes169249856","reef_database_bytes1451728896","reef_wal_bytes0"]}
- manage:
{"phase":"manage","scale":1.0,"namespaces":6003,"list_all_ms":70.3,"metadata":{"p50":3.2,"p95":5.1,"p99":6.9,"n":100},"patch":{"p50":10.6,"p95":13.6,"p99":17.1,"n":50},"forget_mind_in_content":{"p50":1396.6,"p95":2264.4,"p99":2804.1,"n":10},"delete_mind":{"p50":14.9,"p95":104.8,"p99":128.5,"n":10},"errors":{},"server":["reef_vector_cache_bytes169249856","reef_database_bytes1446993920","reef_wal_bytes8775632"]}
- mixed/cold/manage done, concurrency collapse 7.6->2.9 qps (1->16 clients); next: locked diag.sh, then delete DB, finish
- diag:
content ann clients 1 qps 5.4 {'p50': 182.3, 'p95': 233.6, 'p99': 287.7, 'n': 33.0} err 0 user/sys cpu per wall 0.71 0.24
content ann clients 8 qps 1.4 {'p50': 6181.3, 'p95': 6897.6, 'p99': 6976.0, 'n': 10.0} err 0 user/sys cpu per wall 0.62 1.09
content bm25 clients 1 qps 15.0 {'p50': 56.9, 'p95': 144.0, 'p99': 162.4, 'n': 92.0} err 0 user/sys cpu per wall 0.85 0.06
content bm25 clients 8 qps 13.7 {'p50': 513.7, 'p95': 1100.2, 'p99': 1343.2, 'n': 86.0} err 0 user/sys cpu per wall 1.2 0.49
people hybrid clients 1 qps 13.3 {'p50': 75.9, 'p95': 96.8, 'p99': 113.6, 'n': 80.0} err 0 user/sys cpu per wall 0.88 0.02
people hybrid clients 8 qps 13.5 {'p50': 599.5, 'p95': 718.9, 'p99': 774.1, 'n': 84.0} err 0 user/sys cpu per wall 1.48 0.34
mind-0 hybrid clients 1 qps 132.9 {'p50': 7.0, 'p95': 10.9, 'p99': 14.4, 'n': 798.0} err 0 user/sys cpu per wall 0.74 0.03
mind-0 hybrid clients 8 qps 61.3 {'p50': 130.2, 'p95': 155.0, 'p99': 173.2, 'n': 371.0} err 0 user/sys cpu per wall 0.69 0.62
up after 5
content hybrid exact clients 1 qps 2.1 {'p50': 406.7, 'p95': 648.1, 'p99': 739.7, 'n': 13.0} err 0 user/sys cpu per wall 1.65 0.5
content hybrid exact clients 8 qps 3.1 {'p50': 2349.8, 'p95': 3055.4, 'p99': 3114.7, 'n': 24.0} err 0 user/sys cpu per wall 1.84 0.36
end
- startup 0/1500/3000/6003 ns: 0.49/3.86/6.75/11.75 s (6003 incl big metas). DB deleted, servers stopped. DONE
