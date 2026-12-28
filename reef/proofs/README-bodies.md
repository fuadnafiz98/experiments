# Bodies.lean: the two forms of a stored document

`reef/bodies.py` stores a document as compact JSON (format 1) or with its dense vectors as binary numbers (format 2). `reef/rewrite.py` converts a database from one to the other. `Bodies.lean` models the bytes of both forms, the reader, the size that is billed, the references of the index and the converter. `scripts/refine_bodies.py` compares the model with the code.

## Run it

From `reef/`, with Lean 4.8.0 on the path:

```sh
lean -DwarningAsError=true proofs/Bodies.lean
OPENBLAS_NUM_THREADS=1 python -m scripts.refine_bodies
REEF_REFINE_SEED=2 REEF_REFINE_CASES=10000 python -m scripts.refine_bodies
```

The first command checks the proofs. The second also runs the model, takes about 50 seconds of processor time and exits with 1 on a difference. `REEF_REFINE_SEED` (default 1) is the seed, `REEF_REFINE_CASES` (default 3000) the number of documents, and `LEAN` the program to use in place of `lean`.

## What is modelled

- **JSON.** Values of every type, nested to any depth, with members in their order. The writer escapes strings as `json.dumps(ensure_ascii=False)` does. The reader accepts compact JSON.
- **Numbers.** An integer is an integer. A floating-point number is the pattern of its 64 bits. The conversions between a double and a float32 or float16 number are defined on patterns, with subnormal numbers and both zeros.
- **Format 2, byte for byte.** The mark, the length of the header, the header, the lengths of the JSON texts, the text with a 0 in place of each vector, and the vectors in little-endian order. Also the cases that stay in format 1: no vector, a vector that would change, a header of 65,536 bytes or more.
- **The converter,** with its search for `,"name":[` and its check that the way back gives the same bytes.

## Theorems

| Theorem | In plain words | Condition |
| --- | --- | --- |
| `decode_encode` | Format 1 gives the document back | document |
| `decode_encodeBinary` | Format 2 gives the document back: each number bit for bit, each member in its place | document, schema |
| `formats_agree` | A reader sees the same document whichever form it was stored in | document, schema |
| `size_encodeBinary` | `bodies.size` is the length of the JSON text in both forms | schema, JSON text of each member under 4 GiB |
| `references_lead_to_vectors` | Every reference made for the index leads to the bytes of its vector, whatever the other attributes are | vectors under 1 MiB |
| `toJson_toBinary` | To format 2 and back restores the **original bytes** | none: any bytes that do not begin with the mark, any schema |
| `toBinary_idempotent` | A second run to format 2 changes nothing | none: any bytes |
| `toJson_idempotent` | A second run to format 1 changes nothing | the first run could read the body |
| `toJson_encodeBinary` | To format 1 gives exactly the bytes that a write in format 1 stores | document, schema |
| `decode_toBinary` | The converter does not change what a reader sees | document, schema |
| `toBinary_encode` | The converter gives exactly the bytes that a write in format 2 stores | document, schema, first member |
| `toBinary_toJson` | From format 2 to format 1 and back restores the **original bytes** | document, schema, first member |
| `parse_print`, `widen_narrow` | The two steps below the others: JSON text gives its value back, and a narrowed number is the same number | document; none |
| `plain_lawful` | The assumption about number texts can be met | none |

`toJson_toBinary` and `toBinary_idempotent` follow from a check that the converter itself makes: it keeps the old bytes unless the way back restores them. They say nothing about the encoder; `toBinary_encode` and `toBinary_toJson` do.

The conditions:

- *document*: every number is finite, and no object has a name twice. A Python dictionary has no name twice, and `bodies.encode` refuses NaN and infinity.
- *schema*: no two vector columns have the same name. The schema is a dictionary.
- *first member*: the document does not begin with one of its vectors. Reef puts `id` first in every document. Without this condition the converter leaves the document in format 1, because it looks for the comma before the attribute. The document stays readable and equal. The random documents include this case.
- The largest vector that a schema may declare has 43,008 bytes, so the limit of 1 MiB holds.

The theorems use the standard axioms of Lean (`propext`, `Classical.choice`, `Quot.sound`) and no others.

## Assumed

`Floats.Lawful` is the one assumption about Python. The text of a finite double consists of digits and `+ - . e E`, has at least one of `. e E`, and gives the same bits when it is read. The comparison checks this for every float16 number, for 60,000 random float32 patterns and 60,000 random doubles.

## What the comparison runs

- **Numbers.** Every finite float16 pattern and every int8 number, and random and extreme float32 patterns, through `bodies.decode` and `bodies.encode_binary`. Doubles next to these numbers show which ones are not exact.
- **Documents.** Random ones through `encode`, `encode_binary`, `size`, `decode`, `converted` in both directions and `references`. SQLite evaluates the expression `bodies.VECTOR` for each reference. Three documents have headers of 65,535, 65,536 and 65,537 bytes.
- **Texts.** JSON with spaces, other escapes, other spellings of numbers, names that come twice, damage and other orders, through `converted` and back.
- **Stored documents.** Written by `Store.write` to a plain and an encrypted, sharded namespace, converted by `rewrite.rewrite` to format 2 and back, each twice, in small steps. The bodies are read from the database. The vectors that the index reads through its references are compared, and the copies that it holds after the way back.
- **Documents written in format 2.** With `REEF_BODY_FORMAT=2`, `Store.write` stores, patches and copies documents whose headers have 250 to 262 bytes, around the 256 bytes that the store reads first when it makes references. The bytes and the vectors that the index reads are compared. Of the default run, 278 documents are of this kind.

The model reads one case per line. The fields are separated by `|`: `document`, the schema, the number texts and the document as tokens; or `text`, the schema, the number texts and the bytes in hexadecimal; or `narrow` or `widen`, the type and the patterns.

## Not covered

- Bodies that are damaged or cut short. The theorems say nothing about them. The code refuses a body that ends within its header or vectors (`tests/test_body_format.py`).
- `rewrite.py` itself. The theorems are about `bodies.converted`, the function that it calls for each document. Its cursor, its SQL and the references of the index are only tested, on 450 stored documents.
- `bodies.stored_references`, which reads the first 256 bytes of a stored body. The theorem is about `references` of a whole body.
- `without_members`, `short_text`, `holds` and `read` with openings, which leave vectors out.
- The conversion of numbers that are not exact in the declared type. The model only says that they are refused.
- Bytes that are not UTF-8, and strings with half of a surrogate pair.
- Python's limits on the depth of JSON and on the digits of an integer. The error of `struct` for a text of 4 GiB or more.
- `bodies.dense`, which reads the vector columns from the schema. The comparison uses it as it is.
- Locks, writers beside the converter, a stop between two steps, and the note of the format in `user_version`. `tests/test_body_format.py`, `tests/test_default_body_format.py` and `tests/test_body_format_lasts.py` test these.
- SQLite, the encryption, numpy and the operating system. The comparison runs them, but no theorem speaks of them.
