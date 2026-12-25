16:06 read the code; design: Lean model of merge_schema/validate_row/public_schema over JSON requests, replay through Store.submit
16:08 definitions compile; proofs next
16:10 monotonicity, confluence, soundness proofs drafted; round trip next
16:16 round-trip proofs done; adding names invariant, witnesses and the evaluator
16:18 proofs/Schema.lean checks without warnings; writing scripts/refine_schema.py
16:19 first run: finding ann:{} (accepted, but treated as unindexed); investigating
16:23 model and store agree on 1669 requests; tuning generator
16:25 finding: drop and retype in one request raises TypeError (HTTP 500) in attributes.entries; reducing
16:27 generator tuned (about 70% accepted); known defect handled explicitly; full run in progress
16:31 17945 requests agree at 3000 traces; planting faults in scratch copies
16:35 6 of 7 faults caught at 300 traces; ann change escaped: adding exhaustive ann and type changes
16:40 done
