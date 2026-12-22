# r9-index report
Base 6eee885, archive in scratch. Corpus big.db: 50,000 docs x 384-d (r8-scan/seed.py), in-process TestClient, median of 5.
## Baseline (before)
backfill 0.0 s
count price Lt 50%                  374.3 ms db950b7e97 ex=50000 by=386660949
count price Gt 1%                   385.9 ms 518a684b0e ex=50000 by=386660949
count score range 10%               377.1 ms 555950b577 ex=50000 by=386660949
count And cat,price                 192.3 ms f5e0cce3f9 ex=50000 by=386660949
count Or price                      427.1 ms ed0c25513e ex=50000 by=386660949
sum price Lt 50%                    423.3 ms 4022638053 ex=50000 by=386660949
sum price Gt 1%                     406.8 ms 7362bcea36 ex=50000 by=386660949
price Lt 50% group cat              434.0 ms 733ab04e09 ex=50000 by=386660949
count group cat                     433.6 ms a6bce15e31 ex=50000 by=386660949
count group tag                     429.1 ms f29065730e ex=50000 by=386660949
sum price group cat                 480.5 ms 3d3a530049 ex=50000 by=386660949
order price asc 10                  467.5 ms f234191271 ex=50000 by=386660949
order price desc 10 incl all        475.6 ms c17b77992a ex=50000 by=386660949
order score desc 10 off 100         565.4 ms 42c6ec6c01 ex=50000 by=386660949
order price, price Lt 50%           608.4 ms beecd19a97 ex=50000 by=386660949
order score, price Lt 50%           596.4 ms 4557b6e859 ex=50000 by=386660949
order price cat Eq                  251.3 ms 5bf175d40a ex=50000 by=386660949
order id asc                        455.3 ms 74b386ebbc ex=50000 by=386660949
count cat Eq (20%)                  233.9 ms d5ed2a4881 ex=50000 by=386660949
count all                            84.3 ms e9615a0b4b ex=50000 by=386660949
rows/s 1754  overwrite rows/s 2095  upsert ms p50 6.27 p95 10.45  size 132349952
rows/s 2012  overwrite rows/s 2604  upsert ms p50 4.06 p95 9.39  size 132337664
rows/s 2009  overwrite rows/s 2424  upsert ms p50 4.65 p95 18.50  size 132329472
payload_totals alone: 57-70 ms of every scan-billed query (JOIN payloads for billed bytes), so it must also become O(1).
Last 3 lines: ingest.py, 10k x 384, 5 numeric attributes (int, uint, 2 float, datetime) + cat, batches of 1000, then 300 single upserts, then 4 batches overwritten.
## Ordered table alone (no readers yet): ordered.update costs 0.42-0.46 s of 8 s for 14.3k docs (~30 us/doc, ~5%); size +2.3%; wall noise between runs is larger (1,570-2,050 rows/s both sides)
## Change 1: table ordered + namespace_sizes, index format 6, light upgrade from 4 (7.7 s for 50k docs)
ordered.py, index.py, index_meta.py; attributes._Planner accepts ranges (only in _matching, never in select(): select bills the candidates); IndexedSource._first_ordered. Hashes incl. billing identical for all 20 shapes.
/home/user/wt/r9/reef/reef/__init__.py
backfill 7.7 s
count price Lt 50%                  413.6 ms db950b7e97 ex=50000 by=386660949
count price Gt 1%                    12.6 ms 518a684b0e ex=50000 by=386660949
count score range 10%                61.1 ms 555950b577 ex=50000 by=386660949
count And cat,price                 141.3 ms f5e0cce3f9 ex=50000 by=386660949
count Or price                      513.8 ms ed0c25513e ex=50000 by=386660949
sum price Lt 50%                    501.8 ms 4022638053 ex=50000 by=386660949
sum price Gt 1%                      13.8 ms 7362bcea36 ex=50000 by=386660949
price Lt 50% group cat              538.3 ms 733ab04e09 ex=50000 by=386660949
count group cat                     503.6 ms a6bce15e31 ex=50000 by=386660949
count group tag                     605.8 ms f29065730e ex=50000 by=386660949
sum price group cat                 497.4 ms 3d3a530049 ex=50000 by=386660949
order price asc 10                    9.0 ms f234191271 ex=50000 by=386660949
order price desc 10 incl all         12.6 ms c17b77992a ex=50000 by=386660949
order score desc 10 off 100           7.8 ms 42c6ec6c01 ex=50000 by=386660949
order price, price Lt 50%             5.6 ms beecd19a97 ex=50000 by=386660949
order score, price Lt 50%            31.8 ms 4557b6e859 ex=50000 by=386660949
order price cat Eq                   13.6 ms 5bf175d40a ex=50000 by=386660949
order id asc                          6.0 ms 74b386ebbc ex=50000 by=386660949
count cat Eq (20%)                  138.5 ms d5ed2a4881 ex=50000 by=386660949
count all                             4.9 ms e9615a0b4b ex=50000 by=386660949
## Change 2: counts, group counts, attribute-only rows for aggregates (query._index_counts, IndexedSource.count_matches/count_values/_aggregate_rows). Hashes identical; new3.txt; existing test edit: r8 'paths' fixture disables the new paths, assertions unchanged
## Tests: tests/test_r9_ordered.py 18 passed. Migration (scratch mig.py, real 6eee885 archive): base seeds 3 namespaces (branch incl.), tree upgrades, base reopens (rebuilds format 4), tree upgrades again, writes from both builds alternate: 38 answers incl. billing identical at every step, verify clean, triggers keep sizes exact under the old build.
## Differential seeds 31,32 x 1500 vs 6eee885 and vs REEF_INDEX=0, 3 configs: cross 0, internal 0; new paths taken: _first_ordered 361, _aggregate_rows 354, count_matches 488, count_values 34. Mutations: 38, 37 caught at once, the survivor (computed attributes) got a test (mut.txt)
## Change 3: cost gate _columns_pay_off (cal.py): small documents lost with 2+ columns. A/B alternating (big, nv small-doc):
count price Lt 50%              	561.7 db950b7e97	416.8 db950b7e97	12.5 db950b7e97	11.4 db950b7e97
count price Gt 1%               	530.3 518a684b0e	390.8 518a684b0e	5.6 518a684b0e	5.0 518a684b0e
count score range 10%           	578.2 555950b577	468.1 555950b577	6.2 555950b577	5.1 555950b577
count And cat,price             	275.1 f5e0cce3f9	228.9 f5e0cce3f9	37.1 f5e0cce3f9	35.8 f5e0cce3f9
count Or price                  	507.8 ed0c25513e	468.1 ed0c25513e	33.9 ed0c25513e	39.8 ed0c25513e
sum price Lt 50%                	459.0 4022638053	470.6 4022638053	128.6 4022638053	126.5 4022638053
sum price Gt 1%                 	416.0 7362bcea36	452.9 7362bcea36	14.9 7362bcea36	13.8 7362bcea36
price Lt 50% group cat          	482.3 733ab04e09	475.4 733ab04e09	211.0 733ab04e09	225.3 733ab04e09
count group cat                 	428.2 a6bce15e31	454.2 a6bce15e31	9.7 a6bce15e31	9.6 a6bce15e31
count group tag                 	465.8 f29065730e	457.4 f29065730e	10.4 f29065730e	10.6 f29065730e
sum price group cat             	511.4 3d3a530049	451.6 3d3a530049	273.3 3d3a530049	227.8 3d3a530049
order price asc 10              	485.3 f234191271	425.7 f234191271	8.5 f234191271	6.7 f234191271
order price desc 10 incl all    	533.4 c17b77992a	462.6 c17b77992a	12.0 c17b77992a	8.9 c17b77992a
order score desc 10 off 100     	513.0 42c6ec6c01	467.9 42c6ec6c01	7.7 42c6ec6c01	6.5 42c6ec6c01
order price, price Lt 50%       	522.5 beecd19a97	466.2 beecd19a97	5.8 beecd19a97	4.2 beecd19a97
order score, price Lt 50%       	506.7 4557b6e859	493.9 4557b6e859	22.8 4557b6e859	20.2 4557b6e859
order price cat Eq              	229.6 5bf175d40a	197.1 5bf175d40a	16.2 5bf175d40a	12.1 5bf175d40a
order id asc                    	514.2 74b386ebbc	497.1 74b386ebbc	8.0 74b386ebbc	6.0 74b386ebbc
count cat Eq (20%)              	210.9 d5ed2a4881	195.8 d5ed2a4881	12.3 d5ed2a4881	9.4 d5ed2a4881
count all                       	81.9 e9615a0b4b	72.0 e9615a0b4b	5.2 e9615a0b4b	3.6 e9615a0b4b
count half         237.2 6076e74f	count half         257.8 6076e74f	count half           2.5 6076e74f	count half           2.3 6076e74f
sum half           250.1 a2be9cdf	sum half           233.6 a2be9cdf	sum half           141.1 a2be9cdf	sum half            80.7 a2be9cdf
sum half group     238.1 2f897070	sum half group     289.8 2f897070	sum half group     303.5 2f897070	sum half group     154.2 2f897070
sum all group      256.2 64d21a90	sum all group      274.4 64d21a90	sum all group      381.6 64d21a90	sum all group      214.3 64d21a90
4 columns          456.4 37444bae	4 columns          453.3 37444bae	4 columns          480.9 37444bae	4 columns          276.6 37444bae
count group        340.8 f68c4031	count group        328.6 f68c4031	count group          5.2 f68c4031	count group          3.1 f68c4031
sum cat 20%        113.0 6401a3fb	sum cat 20%        114.2 6401a3fb	sum cat 20%        100.7 6401a3fb	sum cat 20%         73.0 6401a3fb
order              330.1 1652b327	order              322.8 1652b327	order                2.1 1652b327	order                1.7 1652b327
order cat          117.0 1f83c6f9	order cat           82.6 1f83c6f9	order cat            7.4 1f83c6f9	order cat            6.9 1f83c6f9
range 2%           290.1 a03ee666	range 2%           194.4 a03ee666	range 2%            11.7 a03ee666	range 2%            11.1 a03ee666
## Differential seeds 41,42 x 1700: 1 difference: cache_hit_ratio on pinned namespace (not this change); rest 0
## Change 4: suite found entries() failing on a stored value of another type (test_write_path): such values now get an UNSORTABLE entry and disable the ordered paths for that field. Also MAX_CONDITIONS=100 (SQLite expression depth 1000).
## Seeds 51,52 x 1500 on final code: cross 0 internal 0. Mutations round 2: 12, 10 caught; 'conditions beyond the limit dropped' led to a stronger test; 'size stays on drop' is equivalent (row stays exact)
