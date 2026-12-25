# operations: read code, models, tests
- reproduced 5 and 6: tests/test_operation_retries.py and tests/test_load_undo.py, 24 failed on unchanged code
- first fix written; recover() now hands over to the retry thread too, because the backfill of Startup can hold up a second recovery
- fixes final, two old tests adapted to restored existing namespace; Durability.tla and refine_durability.py have a retry worker
- Lean model updated and equal on 1260 traces; refine_durability equal on 60 histories; TLC running
- all checks passed; report
