# Reef benchmark results

|  | baseline-10k-384 |
| --- | --- |
| host.git_commit | 8f3e4018c9ab6d90e187cb4f2fe2d45a56406690 |
| host.cpu | Intel(R) Xeon(R) Processor @ 2.30GHz |
| host.cores | 4 |
| host.ram_gb | 15.7 |
| host.python | 3.12.3 |
| host.numpy | 2.3.5 |
| host.sqlite | 3.45.1 |
| host.platform | Linux-6.18.44-fc-v1607-x86_64-with-glibc2.39 |
| config.docs | 10,000 |
| config.dims | 384 |
| config.queries | 30 |
| config.counts | {'ann_filter_score': 20, 'bm25_filter': 15, 'hybrid': 15, 'order_by': 15, 'aggregate': 15, 'point_writes': 10, 'restart': 10} |
| config.seed | 0 |
| config.batch | 1,000 |
| config.threads | 4 |
| config.duration | 10.0 |
| config.writer_batch | 10 |
| total_s | 427.0 |

## startup

| metric | baseline-10k-384 |
| --- | --- |
| healthz_s | 0.631 |
| server_peak_rss_mb | 69.4 |
| server_rss_mb | 69.4 |

## ingest

| metric | baseline-10k-384 |
| --- | --- |
| docs | 10,000 |
| batch_size | 1,000 |
| request_mb | 76.2 |
| docs_per_s | 1,276.0 |
| mb_per_s | 9.72 |
| wall_docs_per_s | 968.3 |
| batch.queries | 10 |
| batch.cold_ms | 988.9 |
| batch.p50_ms | 712.2 |
| batch.p95_ms | 988.4 |
| batch.p99_ms | 1,085.0 |
| batch.mean_ms | 760.9 |
| batch.qps | 1.28 |
| db_bytes | 82,874,368 |
| db_mb | 79.0 |
| server_peak_rss_mb | 119.7 |
| server_rss_mb | 100.0 |
| workload_s | 10.3 |

## ann

| metric | baseline-10k-384 |
| --- | --- |
| queries | 30 |
| cold_ms | 1,497.8 |
| p50_ms | 1,224.6 |
| p95_ms | 1,884.3 |
| p99_ms | 1,973.8 |
| mean_ms | 1,354.5 |
| qps | 0.74 |
| recall_at_10 | 1 |
| recall_at_100 | 1 |
| top100.queries | 6 |
| top100.cold_ms | 1,145.0 |
| top100.p50_ms | 1,247.4 |
| top100.p95_ms | 1,302.9 |
| top100.p99_ms | 1,309.7 |
| top100.mean_ms | 1,224.1 |
| top100.qps | 0.83 |
| server_peak_rss_mb | 300.4 |
| server_rss_mb | 160.3 |
| workload_s | 48.1 |

## knn

| metric | baseline-10k-384 |
| --- | --- |
| queries | 30 |
| cold_ms | 1,238.0 |
| p50_ms | 1,161.8 |
| p95_ms | 1,249.5 |
| p99_ms | 1,274.8 |
| mean_ms | 1,165.2 |
| qps | 0.86 |
| recall_at_10 | 1 |
| recall_at_100 | 1 |
| top100.queries | 6 |
| top100.cold_ms | 1,260.7 |
| top100.p50_ms | 1,161.8 |
| top100.p95_ms | 1,238.2 |
| top100.p99_ms | 1,245.7 |
| top100.mean_ms | 1,175.2 |
| top100.qps | 0.84 |
| server_peak_rss_mb | 300.6 |
| server_rss_mb | 173.1 |
| workload_s | 42.3 |

## ann_filter_cat

| metric | baseline-10k-384 |
| --- | --- |
| queries | 30 |
| cold_ms | 1,082.4 |
| p50_ms | 1,128.9 |
| p95_ms | 1,262.3 |
| p99_ms | 1,307.1 |
| mean_ms | 1,137.7 |
| qps | 0.88 |
| recall_at_10 | 1 |
| selectivity | 0.05 |
| recall_at_100 | 1 |
| top100.queries | 6 |
| top100.cold_ms | 1,098.0 |
| top100.p50_ms | 1,081.0 |
| top100.p95_ms | 1,165.4 |
| top100.p99_ms | 1,171.3 |
| top100.mean_ms | 1,093.4 |
| top100.qps | 0.91 |
| server_peak_rss_mb | 300.6 |
| server_rss_mb | 186.9 |
| workload_s | 40.8 |

## ann_filter_tenant

| metric | baseline-10k-384 |
| --- | --- |
| queries | 30 |
| cold_ms | 1,128.6 |
| p50_ms | 1,032.9 |
| p95_ms | 1,241.2 |
| p99_ms | 1,282.0 |
| mean_ms | 1,070.0 |
| qps | 0.93 |
| recall_at_10 | 1 |
| selectivity | 0.0101 |
| recall_at_100 | 1 |
| top100.queries | 6 |
| top100.cold_ms | 1,043.4 |
| top100.p50_ms | 1,309.8 |
| top100.p95_ms | 1,574.4 |
| top100.p99_ms | 1,588.4 |
| top100.mean_ms | 1,290.1 |
| top100.qps | 0.8 |
| server_peak_rss_mb | 300.6 |
| server_rss_mb | 191.8 |
| workload_s | 39.8 |

## ann_filter_score

| metric | baseline-10k-384 |
| --- | --- |
| queries | 20 |
| cold_ms | 1,272.8 |
| p50_ms | 1,070.5 |
| p95_ms | 1,174.5 |
| p99_ms | 1,184.3 |
| mean_ms | 1,089.6 |
| qps | 0.91 |
| recall_at_10 | 1 |
| selectivity | 0.4946 |
| recall_at_100 | 1 |
| top100.queries | 4 |
| top100.cold_ms | 1,049.9 |
| top100.p50_ms | 1,138.1 |
| top100.p95_ms | 1,197.5 |
| top100.p99_ms | 1,202.8 |
| top100.mean_ms | 1,146.9 |
| top100.qps | 0.89 |
| server_peak_rss_mb | 300.6 |
| server_rss_mb | 219.8 |
| workload_s | 26.6 |

## bm25

| metric | baseline-10k-384 |
| --- | --- |
| queries | 30 |
| cold_ms | 1,773.9 |
| p50_ms | 1,910.8 |
| p95_ms | 2,160.6 |
| p99_ms | 2,166.8 |
| mean_ms | 1,913.7 |
| qps | 0.52 |
| mean_hits | 10.0 |
| server_peak_rss_mb | 300.6 |
| server_rss_mb | 255.6 |
| workload_s | 57.3 |

## bm25_filter

| metric | baseline-10k-384 |
| --- | --- |
| queries | 15 |
| cold_ms | 1,691.2 |
| p50_ms | 1,774.7 |
| p95_ms | 1,840.1 |
| p99_ms | 1,852.1 |
| mean_ms | 1,767.1 |
| qps | 0.57 |
| mean_hits | 10.0 |
| server_peak_rss_mb | 300.6 |
| server_rss_mb | 260.2 |
| workload_s | 26.4 |

## hybrid

| metric | baseline-10k-384 |
| --- | --- |
| queries | 15 |
| cold_ms | 2,117.9 |
| p50_ms | 2,337.2 |
| p95_ms | 2,790.7 |
| p99_ms | 2,864.1 |
| mean_ms | 2,335.0 |
| qps | 0.43 |
| mean_hits | 10.0 |
| server_peak_rss_mb | 315.2 |
| server_rss_mb | 252.2 |
| workload_s | 34.8 |

## order_by

| metric | baseline-10k-384 |
| --- | --- |
| queries | 15 |
| cold_ms | 1,002.8 |
| p50_ms | 1,226.5 |
| p95_ms | 1,400.8 |
| p99_ms | 1,437.4 |
| mean_ms | 1,191.8 |
| qps | 0.85 |
| exact_fraction | 1 |
| server_peak_rss_mb | 315.2 |
| server_rss_mb | 246.4 |
| workload_s | 17.7 |

## aggregate

| metric | baseline-10k-384 |
| --- | --- |
| queries | 15 |
| cold_ms | 1,156.7 |
| p50_ms | 1,072.2 |
| p95_ms | 1,432.5 |
| p99_ms | 1,495.6 |
| mean_ms | 1,140.5 |
| qps | 0.88 |
| exact_fraction | 1 |
| server_peak_rss_mb | 315.2 |
| server_rss_mb | 245.4 |
| workload_s | 17.1 |

## point_writes

| metric | baseline-10k-384 |
| --- | --- |
| upsert.queries | 10 |
| upsert.cold_ms | 5.1 |
| upsert.p50_ms | 3.93 |
| upsert.p95_ms | 4.12 |
| upsert.p99_ms | 4.15 |
| upsert.mean_ms | 3.92 |
| upsert.qps | 246.6 |
| patch_rows.queries | 10 |
| patch_rows.cold_ms | 1,098.0 |
| patch_rows.p50_ms | 1,038.8 |
| patch_rows.p95_ms | 1,126.4 |
| patch_rows.p99_ms | 1,146.2 |
| patch_rows.mean_ms | 1,050.2 |
| patch_rows.qps | 0.95 |
| delete.queries | 10 |
| delete.cold_ms | 956.0 |
| delete.p50_ms | 1,018.5 |
| delete.p95_ms | 1,048.9 |
| delete.p99_ms | 1,051.8 |
| delete.mean_ms | 1,016.2 |
| delete.qps | 0.99 |
| patch_by_filter.queries | 10 |
| patch_by_filter.cold_ms | 1,050.2 |
| patch_by_filter.p50_ms | 1,065.3 |
| patch_by_filter.p95_ms | 1,160.3 |
| patch_by_filter.p99_ms | 1,169.2 |
| patch_by_filter.mean_ms | 1,077.3 |
| patch_by_filter.qps | 0.93 |
| server_peak_rss_mb | 315.2 |
| server_rss_mb | 245.6 |
| workload_s | 31.4 |

## concurrency

| metric | baseline-10k-384 |
| --- | --- |
| threads | 4 |
| duration_s | 18.0 |
| writer_batch | 10 |
| reader.queries | 8 |
| reader.cold_ms | 8,675.7 |
| reader.p50_ms | 8,680.9 |
| reader.p95_ms | 9,698.7 |
| reader.p99_ms | 9,771.4 |
| reader.mean_ms | 8,797.8 |
| reader.qps | 0.44 |
| writer.queries | 178 |
| writer.cold_ms | 43.2 |
| writer.p50_ms | 47.4 |
| writer.p95_ms | 85.2 |
| writer.p99_ms | 189.6 |
| writer.mean_ms | 54.4 |
| writer.qps | 9.87 |
| server_peak_rss_mb | 939.6 |
| server_rss_mb | 558.0 |
| workload_s | 19.3 |

## backup

| metric | baseline-10k-384 |
| --- | --- |
| seconds | 0.35 |
| backup_mb | 93.1 |
| server_peak_rss_mb | 939.6 |
| server_rss_mb | 558.0 |
| workload_s | 0.35 |

## restart

| metric | baseline-10k-384 |
| --- | --- |
| stop_s | 0.164 |
| healthz_s | 0.411 |
| first_query_ms | 1,518.4 |
| recall_at_10 | 1 |
| queries | 10 |
| cold_ms | 1,518.4 |
| p50_ms | 1,276.9 |
| p95_ms | 1,436.0 |
| p99_ms | 1,497.4 |
| mean_ms | 1,286.8 |
| qps | 0.76 |
| server_peak_rss_mb | 297.2 |
| server_rss_mb | 128.9 |
| workload_s | 13.7 |

