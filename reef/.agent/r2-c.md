# Round 2, lane c

## C1 cases for the rows marked done
Started. Baseline: 287 cases, all as recorded, 16 s; 882 of 1329 done rows have a case, 447 have none.
Plan: extend compatibility/runner.py with SDK steps and model_endpoint.py with reranking and recorded requests; write cases with a scratch generator; done rows may have a skip reason in compatibility/README.md.
Runner extended (compatibility/sdk.py new, model_endpoint.py reranks and records). Generator scripts in the scratch folder r2/c/gen (lib.py, c_*.py, run.py); c_w.py (writes, 100 rows) agrees. Next: queries, filters, text, then schema/data/service/sdk, then flush to compatibility/cases.
All cases written (192 new, 479 in total, 59 s) and skip reasons in compatibility/README.md; test renamed to test_every_applicable_row_has_a_case_or_a_reason. Case files are now the source; do not regenerate.
Left for C1: update the cases F13, F63, F65, A168 and others that lanes a and b close (their product changes are already visible); evidence notes for D83, D170, S224, Q202 in API-MAP.md; README counts.

## C2 property checks
Started.
(i) tests/test_r2c_row_order.py, (ii) tests/test_r2c_idempotent_settings.py, (iii) tests/test_r2c_schema_round_trip.py, (iv) tests/test_r2c_permission_matrix.py written and passing; two findings, each with one skipped example.

### Findings
- r2c-1: the metadata schema of a namespace with an embedded attribute, sent back to the same namespace, is refused: 400 "$embed_source must match embedding target embed_source". Older than round 2 (same on the committed code). A new namespace accepts it. Place: the alias loop at the end of merge_schema in schema.py. Reproduce: remove the skip of test_the_shown_schema_of_an_embedded_attribute_can_be_sent_back.
- r2c-2: GET /v1/.../schema shows `ann: true` or `ann: {distance_metric}` depending on how the namespace was created; two namespaces with equal metadata differ there. Reproduce: the skipped test in test_r2c_schema_round_trip.py. Same area as map row K32.
- Seen, not a defect: rows {a: 1} then {a: 1.5} are refused and the other order is accepted; the schema page says that the type comes from the first occurrence.

C2 DONE. Row order was also run with 250 sets from seed 1000: no failure.

## C1 end: DONE

- 483 cases (421 done, 56 partial, 6 missing), all as recorded, 59 s on a busy machine.
- Applicable rows 1587: 1361 have a case (1286 done, 69 partial, 6 missing), 226 a reason (53 done, 134 partial, 39 missing).
- Closed by lanes a and b: F63, F65, A168, K12, F67, F101, F104, F105, Q218, S66 are now done in API-MAP.md, with cases. F13 stays partial: 64 levels, while the page says "as deep as you need".
- If lane b's index work is taken back, the cases F67, F101, F104 and F105 fail (they read the plan of explain_query).

## C3 Documents: DONE

- README (Selective filters, encrypted payloads), COMPATIBILITY.md (glob, Glob, encryption default), API-MAP.md. Lane b has written no "Needs" yet; the gate checks for one.

## Needs

- Gate: r2c-1 and r2c-2 above are in schema.py (lane a's file); remove the two skips when fixed.
- Gate: state table of docs/COMPAT-ROUNDS.md.
