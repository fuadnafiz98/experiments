# The model of schema inference and evolution

[Schema.lean](Schema.lean) models how the schema of a namespace comes about and changes: `merge_schema`, `validate_row` and `public_schema` in [schema.py](../reef/schema.py), and the conditions that a write adds in [store.py](../reef/store.py) and [writes.py](../reef/writes.py). [refine_schema.py](../scripts/refine_schema.py) compares the model with the real code.

## Commands

Run them from `reef/`, with Lean 4.8.0 on the path or its program named in `LEAN`.

```sh
lean -DwarningAsError=true proofs/Schema.lean
python -m scripts.refine_schema
REEF_SCHEMA_SEED=2 REEF_SCHEMA_TRACES=3000 python -m scripts.refine_schema
```

The first command checks the theorems. The second checks them too and compares 10,345 requests of seed 1, in one to three minutes. It exits with 1 on any difference, and also if a run of 1,000 histories or more never reached one of the situations in `EXPECTED`.

## What is modelled

A schema is a list of names with their settings: type, `ann`, `filterable`, `regex`, `glob`, `fuzzy`, `full_text_search` with all of its options, and `sparse_knn`. A request is an optional `create_namespace`, an optional metric, schema updates and documents to upsert. `step` gives the namespace after a request, or `none` if the request is rejected. `commit` keeps the old namespace in that case, and `history` runs a list of requests.

`merge` follows the loop of `merge_schema`, `guess` the inference of a type from a value, `fits` the check of a value against a type, and `closes` the conditions on the whole outcome: 1,024 attributes, 8 vector attributes, no new vector attribute in an existing namespace, a metric for vectors, a vector in every document. `metadata` and `published` are the two wire forms of a schema: the one in the namespace metadata and the answer of the schema endpoint.

## What the theorems say

A rejected request changes nothing. For the model this is so by definition: `commit` returns the old namespace if `step` gives none. That it holds for the code is shown by the comparison, which reads the namespace record and all documents before and after every rejected request. The second and third theorem say which requests are rejected as a whole.

| Theorem | Meaning |
| --- | --- |
| `rejected_request_changes_nothing` | The definition of `commit`, restated. |
| `rejected_row_rolls_back` | One document that no schema admits undoes the documents around it and the schema changes of its request. This is `rollback` of [Reef.lean](Reef.lean) with schemas for states and documents for operations. |
| `conflicting_value_rolls_back` | So does one value that conflicts with a stored type, in any document of the request, if the request does not name the attribute. |

Accepted changes are monotone:

| Theorem | Meaning |
| --- | --- |
| `type_never_changes`, `type_is_stable` | The type, `ann` and `sparse_knn` of an attribute stay the same through one request, and through any history, that does not drop the attribute. |
| `id_and_vectors_are_permanent` | No history at all can drop or retype the ID or a vector attribute. The code has two guards for vectors, in `merge_schema` and in `store.py`; the script also calls `merge_schema` alone. |
| `documents_change_no_settings` | An attribute that the `schema` of a request does not name keeps all of its settings, whatever the documents hold. |
| `vectors_are_fixed_at_creation` | An existing namespace gains no vector attribute. |
| `metric_never_changes` | A distance metric stays once it is set. |
| `schema_is_bounded` | No history leads to more than 1,024 attributes or 8 vector attributes. |
| `history_sound` | Every schema that a history leads to has unique valid names and valid settings. |
| `drop_frees_the_type` | An example: one request can drop an attribute and give its name another type. |

The code widens no type. An int attribute never becomes a float, and a scalar never an array. These are all the changes that it permits to an existing attribute:

- `filterable`, `regex`, `glob` and `fuzzy` may be turned on and off, within what the type supports. The ID stays filterable.
- `full_text_search` may be turned on and off and may get other options. Another form with the same options leaves the stored form.
- `ann` may be written in another form with the same meaning. The stored form stays.
- `embed` may be added or removed (not modelled).
- An attribute that is neither the ID nor a vector may be dropped.

Order of the documents:

| Theorem | Meaning |
| --- | --- |
| `accepted_orders_agree` | If two orders of a batch are both accepted, they lead to the same schema. |
| `uniform_batch_any_order` | If all values of each attribute without a type infer the same type, or are null, then every order is accepted or none is. |
| `order_decides_mixed_numbers`, `order_decides_empty_lists` | Without that condition the order does decide: `0.5` then `1` is accepted, `1` then `0.5` is not; `[]` then `1` is accepted, `1` then `[]` is not. In the first case the stored `[]` becomes null, since the attribute is a number; `tests/test_r1a_empty_arrays.py` covers that. |

The wire forms:

| Theorem | Meaning |
| --- | --- |
| `metadata_roundtrip` | The metadata form of any reached schema can be sent back as the schema of a new namespace, and gives the same metadata again. |
| `published_roundtrip` | The same for the answer of the schema endpoint. |
| `metadata_sent_back_changes_nothing`, `published_sent_back_changes_nothing` | Sending either form back to the same namespace leaves every stored setting as it is. |
| `searchable_id_roundtrips` | An example: the settings of an ID with `glob` come back unchanged in both forms. |
| `empty_ann_means_on`, `empty_ann_is_never_stored` | `ann: {}` in a request has the same outcome as `ann: true`, and no history leads to a stored `ann: {}`. |

## Defects found and fixed

1. **The schema of a searchable ID could not be sent back (fixed).** Both wire forms leave out that the ID is filterable, and the default for an attribute with `glob`, `regex`, `fuzzy` or full-text search is false. Creating a namespace from the answer failed with "id must be filterable". The default for the ID is now true; an explicit `filterable: false` is still refused. Sending the answer back to the same namespace was accepted, but replaced a stored `full_text_search: true` by the object with all options, which built the text index again for any attribute. Settings that stand for the same options now leave the stored form.
2. **`ann: {}` was half on (fixed).** It was accepted and indexed like `ann: true`, but documents could lack the vector, and the metadata showed `{}` without the metric. All fields of the object are optional, so an empty one now means `ann: true` and is stored as that. A `{}` that an older version stored is shown as true, and the next write replaces it. The model starts from an empty store and has no such state; `tests/test_schema_sent_back.py` covers it.
3. **An array attribute dropped and used for a single value in one request (fixed).** It failed with status 500, and other new types left entries of the old type in the index. Fixed histories of the comparison and `tests/test_text_rebuild.py` cover it.
4. **The answer of the schema endpoint left out `sparse_knn` (fixed).** A namespace created from the answer lost the setting without an error, so `published_roundtrip` held only for schemas without it. The answer shows the setting now, and the theorem has no exception.

## What the comparison does

It sends random histories of up to eight requests through `Store.submit` and `Store.update_schema`, each to a new namespace of a real store. The requests mostly suit the schema that the store has at that point, and otherwise break one of its rules. For a batch of two or more documents it sends the same history again with the last batch in another order. Fixed histories are added: every change from one type to another, every change of `ann` and `sparse_knn` on an existing attribute, and the limits of 1,024 attributes and 8 vectors.

After every request it compares acceptance, metric, the stored schema with every setting, both wire forms, and what importing each wire form gives. The model reads the same JSON as the store. The script also checks on the store itself that every wire form can be imported and gives itself again, that sending it to the same namespace changes nothing, that a rejected request leaves the namespace record and all documents as they were, that types never change without a drop, and that two accepted orders agree.

The random requests are shaped with the product's own `merge_schema`, so a fault there also changes what is generated.

Nine faults were planted in copies of the code, and the script failed on each: vector attributes that `merge_schema` lets drop, the old index entries kept after a new type, a changed type accepted, an int attribute widened by a float, a changed `ann` accepted, the schema of a rejected request kept, `late_interaction` missing from the metadata, a limit of 1,025 attributes, and a list typed by its first number only.

## What is not covered

- Native embedding (`embed`) and the aliases that start with `$embed_`.
- Patches, deletes, conditional writes, columns, copies and branches. A document that a condition refuses does not contribute to the schema; that is not modelled.
- Duplicate document IDs in a batch, and the check of stored strings when `filterable` is turned on. Both depend on documents, not on the schema. The generator avoids them.
- The limits of 8 MiB for a value and 64 MiB for a document. The generator does not reach them.
- Parsing. Whether a string is a UUID, a datetime or Base64 is a parameter of the model, and the theorems hold for every answer. The script fills it from the Python standard library. The decoding of the request's JSON into the model is executable Lean without theorems.
- Floating point. A number is an exact decimal fraction, and only its range matters. Numbers without a JSON form, such as NaN, are not generated.
- The stored values themselves: the model says whether a value is accepted, not how it is normalised.
- The order of attributes in a response, SQLite, the operating system, and concurrent requests.
- The error messages. Only acceptance is compared.
