# model-vector_cache
- 16:25 read code; design: VectorCache.tla (db per place, LRU cache, readers with snapshots), VectorCacheTrace.tla replayed by TLC, threads under a seeded scheduler
- 16:33 spec parses, first config 162324 states clean; splitting into several configurations to stay under 5 min
- 16:45 wrote VectorCacheTrace.tla and scripts/refine_vector_cache.py
- 16:52 refinement passes on 250 traces; sizing configurations; running 3000 traces
- 16:58 3000 traces pass; 8 of 9 planted faults caught; focusing traces for 'older replaces'
- 17:02 configs split: main, Rebuild, Budget, Rollback, Live, Fault; final 3000-trace run started
- 17:11 3000 traces, 210557 states, pass; rerunning faults
- 17:18 all 9 planted code faults caught; checking model faults by simulation
- 17:23 done; README written
