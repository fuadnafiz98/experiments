# Who may read what

[Scope.lean](Scope.lean) models [scoped.ts](../apps/web/lib/scoped.ts), through which every search and count for a person goes to Reef: the channels of a person, the filter that goes to Reef, and the second check of the answer in the app database. The model also has the part of the filter language that Shoal sends, and evaluates it. [refine-scope.ts](../scripts/refine-scope.ts) compares the model with the real functions.

Two files query Reef without it, for maintenance: `rebuild.ts` reads the hashes of texts, and `index-admin.ts` measures recall and explains plans for administrators. The model does not cover them. `direct-queries.test.ts` fails when another file sends queries.

## Commands

Run these from `shoal/` with Node.js 22 and Lean 4.8.0 on the path. `npm run verify:scope` runs the first two.

```sh
lean -DwarningAsError=true proofs/Scope.lean
node --disable-warning=ExperimentalWarning --import tsx scripts/refine-scope.ts
SHOAL_SCOPE_SEED=2 SHOAL_SCOPE_WORLDS=1000 node --disable-warning=ExperimentalWarning --import tsx scripts/refine-scope.ts
```

`LEAN` names another Lean binary. The comparison takes about half a minute with its defaults and returns 1 on a difference, or if one of nine kinds of comparison never happened.

## What the theorems say

A person may read a public channel, and any private channel or direct message with a membership (`MayRead`). "Any answer" means that nothing is assumed about the index: it may ignore the filter, invent rows and report false channels or counts.

| Theorem | Meaning |
| --- | --- |
| `searched_exact` | The channels of a person are the ones they may read, without archived channels |
| `permission_exact` | The permission filter passes the rows of the listed channels and no others, also for one channel and for none |
| `withViewer_intersects`, `caller_never_widens` | Whatever filter a caller adds, the result is an intersection with the permission |
| `sent_filter_reads_only_readable` | An index that keeps to the filter reads only rows in channels that the person may read, for every caller filter, choice of channels and queue of writes |
| `within_only_narrows` | Choosing channels never adds one |
| `every_row_is_readable` | For any answer of the index, each row that `scopedQuery` returns is a record of the app, under the channel it is in when the answer arrives, which the person asked about and may then read |
| `scored_rows_are_readable` | The same for orders by a score, whichever waiting rows are taken |
| `every_group_is_readable` | For any answer, each count or facet group names a channel that the person may read |
| `group_without_channel_is_dropped`, `total_is_never_used` | A count that names no channel goes no further |
| `told_iff_something_hidden` | The caller hears that counts may be wrong exactly when a group was dropped |
| `fused_rows_are_readable` | The same check holds for fused rankings |
| `highlights_show_readable_texts` | A marked text is the app's own text of a readable row |
| `vectors_are_of_readable_rows` | A vector goes further only under the id of a readable row |
| `suggestions_come_from_readable_texts` | The texts that spelling suggestions are taken from are readable |
| `no_private_rows_without_membership` | Without a membership nobody gets a row of a private channel or direct message, administrator or not, also if they left while the search ran. |
| `administrators_get_the_same_answer` | Being an administrator changes nothing in the answer. The model has no other place for administrators, so this rests on the comparison, where four in ten people are administrators |
| `hidden_records_leave_no_trace` | Two databases that differ only in hidden records give the same answer to every reply of the index |
| `hidden_index_rows_leave_no_trace` | With an index that keeps to the filter, removing all hidden rows from it changes no row and no count |
| `counts_add_up_to_readable_rows` | With such an index, the groups of a facet add up to the number of readable rows that meet the filter |
| `readable_rows_are_found` | With such an index, the check does not lose a readable row that meets the filter |

The theorems use no `sorry` and no axiom beyond the three of Lean's own library (`propext`, `Quot.sound`, `Classical.choice`).

### What they assume

- `every_group_is_readable` needs `channel_id` among the fields that a query groups by. All counts of Shoal have it.
- `suggestions_come_from_readable_texts` needs ids that are unique within a table, which the primary keys ensure.

### Finding, fixed

`scopedQuery` read the rows whose write waits before it asked Reef. When a message moved to another channel while the request ran, it was returned once more under its old channel, and `countMessages` counted it there, also for somebody who could not read the new channel. The theorems needed an assumption, `Fresh`, that excluded this. Now `scopedQuery` reads these rows again when Reef has answered. The model looks them up in the same way, so the theorems hold without the assumption, and the comparison no longer allows such a case. `scoped.test.ts` tests it.

## What is compared

The default run uses seed 1 and makes 160 small databases with people, administrators, public, private and archived channels, direct messages, messages, threads, decisions and documents. Memberships, channels and rows change before and during requests, some with their write waiting in the queue and some with it lost. The test server of [fake-reef.ts](../apps/web/lib/testing/fake-reef.ts) stands in for Reef. In half of the cases it keeps to the filter, in a quarter it ignores it, and in a quarter it also invents rows, channels and counts.

| Comparison | Default run |
| --- | --- |
| Cases, each one call or two of the real functions | 4,000 |
| Requests whose filter equals the filter of the model and passes the same rows of an index | 6,067 |
| Rows whose channel was looked up again | 7,791 |
| Words traced to the channel in which they were said | 1,052 |
| Rows with a waiting write whose channel the person left during the request | 68 |
| The same with a channel that was archived | 87 |
| Rows with a waiting write that moved to another channel during the request | 14 |

All seven query functions of `scoped.ts` are called directly, and `countMessages`, `respelled` and `search` through their own code. The rows of `scopedQuery` (id, channel, score) and its groups must equal those of the model, in the same order; fused rows are compared as a set, and for `scopedChannelQueries` and `search` only the filters or the permission of what comes back are checked. With an index that keeps to the filter, `countMessages` must equal a count over the readable rows of the app. The tables are read with plain SQL for the model, not through `store.ts`, so a wrong permission rule there is a difference too.

## What is not covered

- The comparison is a test on random cases, not a proof that the TypeScript code equals the model.
- Conditions on words, such as `ContainsAnyToken`, `Fuzzy` and `Glob`. In the model each one is an arbitrary set of texts, so the theorems hold for any meaning. The comparison takes the set from `meets` in `app-query.ts`. Whether Reef means the same by them is tested elsewhere.
- Reef itself, SQLite, the SDK, HTTP and the real tokenizer, embeddings and scores. Scores are passed through as text. For orders by a score the model says which rows may be there and not in which order.
- False counts for a channel that the person may read. If Reef ignores the filter of the caller but reports the right channel, the group passes. `told_iff_something_hidden` covers only groups that were dropped.
- What the scores, the time or the number of rows read tell about hidden rows. A lying index could also send a wrong vector under a readable id, or text in the passage number of a readable document.
- Limits per attribute, `Sum` and `CountDistinct` for waiting rows, and lists of values such as reactions.
- The split into an open and an encrypted namespace (`parts.ts`), sessions and sign-in, and everything that reads the app database without a search.
- A thread in the search results shows the first message as its title but checks the channel of the thread. That is safe as long as both are in one channel, which `moveThread` ensures. The model does not have it.
