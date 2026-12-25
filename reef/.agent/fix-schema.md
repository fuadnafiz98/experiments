# fix-schema log
- both defects reproduced by tests/test_schema_sent_back.py on unchanged code, schema.py fixed
- model, script and README in step; comparison seeds 1 (1500 and 1000) and 2 agree; 226 module tests pass
- found: sending back full-text settings to the same namespace started an index rebuild (stored true became the full object); fixing in merge_schema and model
- final: Schema.lean and refine_schema pass via check_models; 280 module tests pass; ruff clean
