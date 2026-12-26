# Lane A log
Design A1: keep [] of an untyped attribute in the stored body; a table untyped_arrays(name,field) in store.py marks such attributes; when the attribute gets an array type the marker goes, when it gets another type the stored [] are removed (null, as before). Old databases: nothing to migrate.
A3 doc: sharding.md 'Re-sending the identical configuration on later writes is allowed; changing it ...'
A1-A3 code edits applied in schema.py writes.py store.py; tests test_r1a_*.py written (seen failing before); next: existing tests, review, Lean sparse theorem, README, refine
Lean+README edited; old db checked

## A1 empty arrays - DONE
Cause: schema.validate_row stored null for [] while the attribute had no type, and writes.apply dropped the name if no type was learned.
Fix: [] stays in the body; table untyped_arrays(name, field) marks the attributes; when such an attribute gets a non-array type (or is dropped) the stored [] are removed, as null was read before.
Existing test changed: tests/test_review_fixes.py test_untyped_attributes_do_not_bloat_stored_documents -> test_untyped_nulls_do_not_bloat_stored_documents (expected [] to be discarded).
## A2 sparse_knn - DONE
public_schema no longer removes it; Schema.lean published_roundtrip has no exception; refine_schema 7407 requests agree.
## A3 sharding - DONE
Store._changes_layout; the same num_shards is accepted, anything else and any encryption refused with the present message; prepare() still embeds before the lock.
## Needs
- lane C: API-MAP rows W111 V66 A255 K15 K30 K31 K71 A161 A162 A355 and the notes at its end; VERIFICATION.md line 55 ("for the schema endpoint without sparse_knn"); COMPATIBILITY.md schema/sharding/Eq [] rows.
- query.py: include_attributes naming an attribute that has only empty arrays and no type still gives 400 Unknown attribute (as before); strict-filters refuses it too.
