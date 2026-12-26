# Round 1, lane b: log

Order: tests first (tests/test_r1b_*.py), then the fixes in reef/api.py, reef/models.py, reef/legacy.py.

## B1 delete of a missing namespace
Page: "If the namespace doesn't exist, turbopuffer returns `404 Not Found` with the message `namespace '<name>' was not found`." No contradiction, so 404.
Plan: api.delete raises Missing inside the transaction (nothing changes, operations are not forgotten); tla/Durability.tla `Invalid` and scripts/refine_durability.py `invalid` get "drop".

## B2 embed.attribute naming a new attribute
Example: "Supplying your own vectors" on the embedding page.
Plan: models.py declares the missing target in the request's schema when the namespace does not exist; called by api.write and legacy write.

## B3 cut of the embedding text
Page: the unit is tokens (context length per model), longer inputs are truncated from the end. The present cut never splits a code point (decode(errors="ignore")).
Plan: default limit from the documented context length of the model, 4 bytes per token (the page's rule of thumb).

Tests written; seen to fail on the old code: B1 (5 tests), B2 (all that create a new target), B3 (cut at the context length for 5 models). B3's "a character is split" was NOT reproduced: test_no_character_is_split passes on the old code.
Code of B1, B2, B3 written, and "drop" added to `Invalid` in tla/Durability.tla and scripts/refine_durability.py (README in step). Left: tests of touched files, check_models '*urability*', scripts.compat, ruff.
Durability: 6 of 6 checks pass. compat: 120/121 at first run, one failure under study.

## Results
B1 DONE. 404 `namespace '<name>' was not found` on v1 and v2; nothing changes, pending copies to that name stay. Durability models and comparison: 6 of 6 pass.
B2 DONE. models.declare_embedding_targets, called by both write routes.
B3 DONE. A split character was not reproduced (the old cut already dropped a partial one). The default limit is now the documented context length of the model at 4 bytes per token; `max_input_bytes` still wins.
Tests: tests/test_r1b_*.py and test_no_comments.py 76 passed; 31 related files run together: only 4 failures, all in lane a's test_r1a_layout_and_schema.py, which was in progress. ruff clean.
scripts.compat: 121/121 with HEAD plus only the files of this lane. On the combined tree 120/121: m7_schema refuses lane a's `sparse_knn` in the schema answer.

## Needs
- Lane a or the gate: decide on m7_schema (`.schema.s.sparse_knn: missing from fixture`).
- Lane a, optional, simpler than the present B2 code: in schema.py `_embedding_config`, change `if target_kind is None and ("attribute" in value or prior is not None):` to `if target_kind is None and prior is not None:`; `_embedding_targets` then creates the target. Then remove declare_embedding_targets from models.py, api.py and legacy.py and adjust one message in test_r1b_embedding_target.py (test_an_existing_namespace_gets_no_new_vector_attribute).
- Lane c: README (default of `max_input_bytes`; `embed.attribute` may name a new attribute in a new namespace; deleting a missing namespace is 404 and does not cancel a pending copy into it) and API-MAP rows S217, S218, A57, K22, K80, D59, D125 (D125 stays partial: tokens are estimated).
