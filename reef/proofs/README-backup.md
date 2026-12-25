# Model of backups and namespace files

[Backup.lean](Backup.lean) models `reef/chunkstore.py` (incremental backups) and `reef/export.py` (namespace files). [refine_backup.py](../scripts/refine_backup.py) runs generated traces through those modules, through `reef/backup.py` and through the model, and fails on any difference.

Run from `reef/` with the development requirements and Lean 4.8.0:

```sh
lean -DwarningAsError=true proofs/Backup.lean
python -m scripts.refine_backup --lean lean --verbose
```

The first command checks the proofs. The second compares 1,500 traces of backup directories and 2,500 cases of namespace files, in about three minutes of processor time. `REEF_REFINE_SEED` sets another seed, `--directories` and `--files` other numbers. The exit code is 1 if the model and the code differ or if a check of the script itself fails. There is no `sorry`, no new axiom and no `native_decide`.

## What is modelled

**Backup directories.** A database file is a list of symbols, cut into chunks of `n`. A directory is a table from digests to chunk contents, the manifests with the names that backups give them, oldest first, and the manifests that were given another name. The commands are `backup`, `prune`, `rename` and `restore`. `backup` may also stop after any number of chunk writes, and `prune` after any number of deleted manifests and then of deleted chunks. `damage` puts any content under the name of a chunk, or deletes it.

**Namespace files.** A namespace is its settings (schema, metric, shards and encryption key name as one value) and its documents in key order. A file is a header, which may be unreadable, and lines, each a document or malformed. `load` writes the lines in requests of `rows` lines and may stop at any of them. If it fails, it takes back what it wrote.

`backup.py` writes the whole file, so its model is the identity. There is no theorem about it, only the comparison.

## What the theorems say

| Theorem | In plain words |
| --- | --- |
| `join_split` | Cutting a file into chunks loses nothing. |
| `restore_backup` | A new backup restores to its file, whatever happened to the chunks in the directory before: `backup` writes a missing or changed one again. |
| `chain_restores` | In a chain base, 1, ..., N the i-th manifest restores to the i-th file. |
| `restore_iff_intact` | A backup restores to its file exactly if all of its chunks are stored with their own content. |
| `restore_never_wrong` | Whatever happened to the chunk files, `restore` refuses or returns the file that was backed up. |
| `damage_detected` | A chunk that is missing or has other content makes `restore` refuse. |
| `step_keeps_restorable` | No command, whole or interrupted, takes from a backup that stays listed a chunk that it needs. This holds in a damaged directory, too. |
| `history_restorable` | After any sequence of commands, some of them interrupted, every listed backup restores to the file that it records. |
| `prune_keeps_newest` | `prune` leaves the newest `keep` backups and all renamed ones. |
| `prune_leaves_no_garbage` | A chunk that is left after `prune` is needed by a backup that is left. |
| `backup_is_newest`, `history_ordered` | The names of backups sort in the order of the backups, also when the clock was set back. |
| `load_dump`, `load_dump_into_empty` | Loading a dump into a new namespace, or an empty one with the same settings, gives the same namespace for any size of the write requests. |
| `accepted_is_complete` | A load that succeeds has read as many lines as the header says, all of them documents. |
| `accepted_loses_nothing` | Every document of the file is then in the namespace, which has as many documents as the header says. |
| `repeated_line_refused` | An example: a file in which a document was lost and another one occurs twice is refused, and the namespace created for it is gone. |
| `truncated_load_leaves_nothing` | A dump that lost lines at its end is refused, and the namespace created for it is gone. |
| `failed_load_changes_nothing` | The same holds for any file on which a load fails. A namespace that existed before is as it was. |
| `failed_load_leaves_nothing` | The first half of this on its own: where there was no namespace, there is none after a failed load. |
| `load_never_overwrites` | A namespace with documents is never changed by a load. |

Three faults that this model found are fixed: `backup` compared only the size of a chunk that it found, `load` compared only the number of lines, and a failed `load` of a file with a repeated ID left the namespace that it had created. The comparison fails if one of them comes back.

The other theorems are lemmas for these.

## How the model is tied to the code

The script writes to a database through `Store`, takes the bytes that a backup must hold from SQLite's `serialize` function, and gives each distinct page of 4,096 bytes a number. A model symbol is such a page. After every command it compares the outcome and the whole directory: the time, size and digests of every manifest and the content of every chunk file. The digest of a chunk is looked up with a SHA-256 computed by the script. Chunks have 16 pages, as in production, in half of the traces, and 4 pages or one in the others. The clock of `chunkstore.py` is replaced so that it stands still or goes back. Interrupted commands are real commands in which `os.replace` or `os.unlink` fails. A file that restores is also opened as a Reef database, its documents are compared with those written, and its index is verified.

For namespace files the script loads real dumps, unchanged or with lines lost, repeated, malformed, unreadable, reordered or added, or with a changed header, into absent, empty and occupied namespaces of five kinds of settings, one of them sharded and one encrypted. It compares the reported outcome and the namespace afterwards. An unchanged dump must be dumped again byte for byte.

## What is assumed and not covered

* The hash is injective. SHA-256 is not, but no collision is known.
* SQLite is not modelled: that its backup API gives a consistent snapshot, that `integrity_check` works, and that a write transaction is atomic. The script compares what they give in its traces. It has no writer beside a backup, a dump or a load.
* The manifest file is assumed to be intact. It has no checksum of its own. If it is changed to name an intact chunk that belongs to another backup at the same position, only `integrity_check` stands in the way, and it does not notice every such mixture.
* The operating system and the disk: that a renamed file is complete and that `fsync` works (the script turns `os.fsync` off). A killed process, which may leave a `.partial` file, and a failure while a file is being written are left to `tests/test_incremental_backup.py`.
* The lock that keeps two commands out of one directory, symbolic links, foreign files in the directory, a full disk, file permissions and the command line.
* Chunk files whose length is not a whole number of pages.
* The bytes of documents in a namespace file. A document is one opaque value in the model; the script uses integers, text, arrays and vectors of exact binary fractions. Rounding of floating-point values, embeddings, the limit of 32 MiB for one write request and another client that writes during a load are not covered. Neither is a load that a signal stops or that loses its encryption key; [test_load_undo.py](../tests/test_load_undo.py) tests these.
* The model and the code are compared on finitely many traces, not proven equal.
