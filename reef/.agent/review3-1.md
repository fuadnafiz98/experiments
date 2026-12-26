# Review 3, area 1 (attribute index)
Tests: tests/test_review3_1.py. Scratch: rv/1 (up.py: upgrades of real old databases, sets.py: schema changes on the present format).
1. CONFIRMED wrong answer: format 4/6 index not yet upgraded, attribute goes filterable false -> true: builder._insert_sets writes only attributes.posted to attrs, but queries on format 4/6 read attrs for texts/arrays/uuids -> no rows. builder.py:569.
2. CONFIRMED wrong answer, then 500 on writes: format 8 index not yet upgraded, attribute dropped: its attrs rows stay for ever (attributes.update gets only posted(before); clear_doubled looks at the wanted schema). Come back as bool: Eq null, group_by, CountDistinct wrong, group_by TypeError, []bool -> bool IntegrityError. builder.py:224, index.py:263.
3. CONFIRMED wrong answer: untyped attribute with only empty arrays in a filter of an aggregation: source.py:828 _aggregate_rows ignores names outside the schema.
4. CONFIRMED (low) untyped attribute with Gt: index 200, scan 400 (candidate_safe, filters.py:31).
5. CONFIRMED slow: aggregation with many Glob/IGlob of one common prefix: each reads all entries (source.py:832 + attributes.py:353, cap 500000): 250 conditions, 60k docs 10 s against 0.5 s with glob-prefix off.
Fuzz: up.py old6/old8, sets.py 60 seeds, id.py 14 seeds: no further differences. DONE.
