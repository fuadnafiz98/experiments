# The model of deleting a namespace in short steps

[NamespaceDrop.tla](NamespaceDrop.tla) models `Store.drop`, `Store.finish_drop` and the check at the creation of a namespace in [store.py](../reef/store.py), the removal of the rows in [builder.py](../reef/builder.py) (`drop`, `finish_drop`), and the job of the worker and its start in [maintenance.py](../reef/maintenance.py). [refine_namespace_drop.py](../scripts/refine_namespace_drop.py) compares the model with the real code.

The harm if it is wrong: a reader or a new namespace of the same name gets documents that somebody deleted, or the documents stay on the disk for good.

## Commands

Run them from `reef/`, with the path of `tla2tools.jar` in `TLA2TOOLS`:

```sh
java -cp "$TLA2TOOLS" tlc2.TLC -workers 2 -config tla/NamespaceDrop.cfg tla/NamespaceDrop.tla
python -m scripts.refine_namespace_drop
```

| Configuration | What it checks | Result |
| --- | --- | --- |
| `NamespaceDrop.cfg` | Safety: 4 rows, 2 for each step, 3 lives of the name, 2 crashes, 1 failure of the job | 210,066 distinct states, 4 seconds |
| `NamespaceDropLive.cfg` | Safety and liveness: 3 rows, 1 for each step, 2 lives, 2 crashes, 1 failure | 11,621 distinct states, 1 second |

## What is modelled

One name and one branch of it. `rows` are the stored rows of all namespaces that had the name, each with the number of the life that wrote it; `payloads` are the documents, which a branch shares. `dropped` is the record that rows of a deleted namespace are left. Every action is one transaction or one change of the queue of the worker. A step removes any rows up to `Limit`, because the real one ends by the clock and chooses the rows by where they lie in the file (`_Windows` in builder.py), from a list that it read before the step. A client that wants to create the name while rows are left (`creator`) removes them itself, next to the worker, or gives up.

`disk` is what a power failure leaves. Every write of a client waits for the disk, the delete itself too. The later steps of a removal do not, so that a slow disk does not hold the write lock. `Copy` is the copy of the write-ahead log into the database, or the sync of any later write. `Crash` ends the process and keeps `stored`; `PowerFailure` goes back to `disk`.

## What is checked

| Name | Meaning |
| --- | --- |
| `NoDeletedRowIsRead` | After the commit of a delete no read returns a row of that namespace. |
| `NewNamespaceIsClean` | A namespace created under the same name never holds an old row. |
| `NothingLeaks` | Rows without a namespace are always recorded, and a document is stored exactly as long as the namespace or its branch has it. |
| `RemovalIsNeverForgotten` | While the server runs, a removal is queued, running, or about to be queued by the start. |
| `OnlyRemovalsAreLost` | A power failure undoes no answered request. What it can bring back are rows of a namespace that is still recorded as deleted. |
| `StepsAreShort` | No transaction removes more than `Limit` rows. |
| `EveryRemovalEnds` | A removal ends, after any number of crashes and failures that the configuration allows. |

## What the comparison does

1. The actions are written a second time in Python. For three small sets of constants, all states and steps are equal to those of TLC. TLC does not name every action, so the names are left out.
2. 300 random histories run on a real store, its start and its worker, with groups of 3 rows, windows of 12 and a clock that belongs to the script. Between two steps other clients write, create the name, branch or delete, the job fails, or a crash copies the files, also in the middle of a transaction. Some crashes are power failures: the files are then those of the last transaction with `synchronous=FULL` or the last copy of the log. After every commit the script reads all tables that have a column `name`, so a table added later is included, and compares them with the specification. A reader looks at the namespace each time, and `index.verify` must find nothing.

Planted faults that the comparison finds: a step that does not look at the record first, a delete that leaves no record, a start that does not go on with the removals, documents removed without their payloads, and a delete that is answered before it is on the disk.

## What is not covered

- A job that fails 8 times in a row is given up until the next start; a client that creates the name removes the rows itself. The model has fewer failures than that.
- `StepsAreShort` counts rows. How long a step holds the write lock, how many pages it writes and how long a removal rests are measured and not modelled; see `phase offboard` of `benchmarks/use_cases/atlassian.py` and `tests/test_namespace_drop_pages.py`.
- A power failure is taken to keep a whole number of transactions. The script does not cut the log inside one.
- The sparse vector index, whose rows have the number of a set and not a name, is covered by `tests/test_namespace_drop.py`.
- SQLite is assumed to commit a transaction as a whole.
