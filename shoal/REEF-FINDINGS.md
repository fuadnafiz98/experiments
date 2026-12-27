# Reef findings

What Shoal needs from Reef and does not get, ordered by how much it matters to this application. Nothing in Reef was changed. Findings are about the Reef in this repository. [A newer Reef](#with-a-newer-reef) solves many of them.

**How it was measured.** Requests went through the official TypeScript SDK to one Reef process on a machine with four cores that also ran other work, with `local/hash-v1` embeddings, except where finding 1, 6, 8, 12, 19, 25, 27 or 29 names a neural model. *Small* is 20,000 messages: 6,750 in `shoal-messages-2025`, 3,211 threads, 577 document passages. *Full* is 200,000 messages: 67,764 in that namespace, 31,251 threads, 3,039 passages. Shoal has since split documents into passages of 600 instead of 1,400 characters, 1,324 at small scale; findings 8, 12, 27 and 29 say where that counts. Times are medians of up to five runs as the client sees them. `In 34` is the permission filter that every request of this app carries: `["channel_id", "In", [34 readable channels]]`. A search should answer within 200 ms.

**How to repeat it.** `npm run findings` for 1 to 4, 6, 8 to 10, 12 and 14. `node --import tsx scripts/<file>` for the rest: `reef-probes.ts` (90 reading requests), `reef-probes-load.ts` (people searching together), `reef-probes-writes.ts` (works on a copy of a namespace), `reef-probes-errors.ts` and `reef-probes-correctness.ts`. Every finding is measured unless it says *read in code*. Two parts of Shoal were built meanwhile, the agent and the scenario suite, and both sets of findings are merged here. Where Shoal now avoids a problem, the finding says how, because the detour costs requests and code that a fix in Reef would remove.

**What is new.** Since Shoal got neural vectors and help for unsure searches, findings 27 and 29 were added, and 1, 2, 6, 8, 22 and 25 have measurements marked *new*. Findings 44 to 46 came with exclusion in the search box and a closer look at encrypted channels. Findings 30 to 43 came with the round that uses the write, schema and maintenance requests and more of the search. Playing 54 journeys with a paid chat model added the parts marked *new, with a chat model* in 8, 12, 19 and 29. Findings 47 to 50 came from a set of 163 scenarios with eight people at once and the work after it, 51 from a review of what somebody outside a private channel can notice, and 52 from the check of Reef's compatibility rounds. The numbers are names, not ranks: 27 and 29 to 52 stand where they belong by impact.

**What is right.** Results were correct wherever they could be checked. 223 comparisons found no difference: counts, monthly groups, newest 50 and BM25 match sets against SQL over the app database, and BM25, offset, `limit.per` and vector results against a second Reef with `REEF_INDEX=0`. At full scale, 108 comparisons against SQL found none either. A written message is found by the next search (write 14 to 17 ms, search 7 to 9 ms). Reef answers 0.5 s after a start with the full database, and the first searches take 0.1 to 0.7 s.

## With a newer Reef

A later state of Reef (commit 37b8b9d) was tried with all tests of Shoal and with the same company. Every answer was the same. Times are for 20,000 messages.

| Finding | Now |
| --- | --- |
| 2. BM25 with a permission filter | Solved: 17 ms instead of 46 for a sentence, and one request instead of one per channel with 200,000 messages |
| 4, 14. Conditions on words, counts per attribute | Solved: a count with words takes 11 ms instead of 1,260, four grouped counts 17 instead of 4,800 |
| 9, 10. Highlight, one result per thread | Solved: 11 ms instead of 1,300, and 17 instead of 1,650 |
| 21, 23, 42. Misspelled attributes, unseen scans, `explain_query` | Solved: `strict-filters`, `x-reef-plan`, `x-reef-warnings` and real plans |
| 29. Nothing says which results are close enough | `max_distance` cuts. Which distance is close still has to be measured per model |
| 36. No request for a backup | Commands for incremental backups and exports, still no request |
| 1. Requests that overlap | Better for counts and short lists. Two long lists at a time still get half as much done as one after the other, see below |
| 5, 19. Results with counts, several namespaces in one request | Unchanged |
| 51. Scores tell about hidden rows | Unchanged, as in turbopuffer. Shoal goes on computing its own |
| 8. Similar words and patterns | Fixed in Reef compatibility rounds 1 to 3: 7 ms instead of 68 for `Fuzzy`, 6 instead of 92 for `IGlob`. `Not` around them still reads every text, finding 52 |
| 31. Reading on after a row | Fixed in Reef compatibility rounds 1 to 3: 8 ms instead of 90 |

Lists of all readable rows with four words, one namespace of 67,000 messages per request, load average 3: 5 requests per second with one client, 2 with
two, 1 with four. Eight people who search together therefore gain less than one alone. The [table in the README](README.md#another-reef) has both.
The other findings were not measured again.

## Blocks the product

### 1. Requests that overlap slow each other down far more than they should

`{"rank_by": ["ts", "desc"], "limit": 20, "filters": In 34}`, repeated for five seconds:

| Clients | Small, answers per second | Small, p50 | Full, answers per second | Full, p50 |
| --- | --- | --- | --- | --- |
| 1 | 101 | 10 ms | 21 | 46 ms |
| 2 | 28 | 69 ms | 3.5 | 580 ms |
| 4 | 2.9 | 1.4 s | 0.4 | 10.7 s |
| 8 | 2.9 | 3.2 s | 0.3 | 29.8 s |

Four people get less than a thirtieth of what one person gets, from requests that are cheap and use an index. BM25 of one word falls from 147 to 16 per second, without any filter from 225 to 81. With 16 people, Reef also answers `429 Server query concurrency limit reached`, and with 32 it refused about 2,000 requests in 15 seconds and answered 31.

**One person is enough.** Reef finishes a request after its client has disconnected. Opening the search page starts counts for three years, and leaving it at once does not stop them. In the access log such requests end as `disconnected` after 30 s, although each takes 0.4 s alone.

| At full scale | Alone | After 1 abandoned request | After 5 |
| --- | --- | --- | --- |
| BM25 of one word, sent to Reef (small: 14, 16 and 780 ms) | 58 ms | 364 ms | 6.0 s |
| "Who knows about the turbidity head?" asked in the app, after abandoned searches | 0.9 s | 3.5 s | 43.7 s |

**What Shoal does now.** It cancels its own request to Reef when a person leaves the page and no longer counts in a second request. The same question after five abandoned searches takes 3.8 s instead of 43.7 s. Reef still finishes the one query it was working on. With several searches at once Reef also answered `429 Namespace query concurrency limit reached`.

- Expected: the total stays at least constant when clients are added, and work ends when nobody waits for it.
- What is behind it: 40 requests cause 211 voluntary context switches with one client and 1.36 million with four, so the threads mostly hand a lock to each other. Setting Python's switch interval to 0.01 ms from outside made four clients three times faster (8.4 per second), which shows that the interpreter lock is part of it but not all.
- Direction: read rows from SQLite in large batches instead of one at a time, run fewer queries at once than the current eight, or answer from several processes. Interrupt a query when its connection closes.

Shoal sent the years one after the other because of this. That did not help when several people searched, so it now lets one query through at a time for everybody (`SHOAL_REEF_QUERIES`). Eight people who search while two post, 20,000 messages, load average 1.4 to 2.9, while Shoal still fused fewer matches:

| Queries sent to Reef at a time | 1 | 2 | 4 | 8 |
| --- | --- | --- | --- | --- |
| Searches per second | 7.4 | 4.7 | 2.7 | 2.2 |

**New: waiting for an embedding provider does not make it worth it either.** Help for unsure searches runs four searches of three scopes, 12 in all with 20 requests to Reef. With `openai/text-embedding-3-small`, new texts and five rounds each, they take 3.3 to 3.7 s one after the other, 4.4 to 6.0 s with the four texts side by side, and 4.9 to 6.1 s all at once.

### 2. BM25 with a permission filter reads the whole namespace

`{"rank_by": ["text", "BM25", "<a sentence>"], "limit": 20, "filters": In 34}`

| Query | Small | Full |
| --- | --- | --- |
| Sentence, no filter | 10 ms | 33 ms |
| Sentence, `In 34` | 1.1 s | 10.5 s |
| Two common words (`photos customer`), `In 34` | 23 ms | 10.8 s |
| `Who should I ask`-type question words only, `In 34` | 23 ms | 14.4 s |
| Documents, `Field safety handbook`, `In 34` | 1.7 s | 12.2 s |
| The same without a filter | 8 ms | 10 ms |

`NotIn`, `Not` and a date range beside the `In` behave the same. This was the reason for the longest waits in the interface.

**One channel at a time is fast.** The same query with `["channel_id", "Eq", …]` for each of the 34 channels, sent as three multi-queries, returns the same rows and scores and costs a fraction:

| Query, all matches | `In 34`, full | 34 times `Eq`, full |
| --- | --- | --- |
| Documents, a sentence | 8.4 s | 0.06 to 0.15 s |
| Messages, `photos customer` | 10.7 s | 0.32 s |
| Messages, four words | 10.5 s | 0.43 s |
| Messages, a sentence | 10.4 s | 0.95 s |
| Messages, one word | 0.09 s | 0.21 s |

The scan starts between 7 and 150 matching passages of 577, so a small namespace is hit as well: 1.5 s against 0.05 s for documents at small scale.

**What Shoal does now.** It searches several words this way and applies the other conditions itself. 48 searches with filters returned the same rows, totals and order as one Reef query with those filters, at both scales. The slowest waits of the scenario suite fell from 39.1 s to 3.8 s. The price is three requests for each year where one should do, and searches that were fast before are slower: the median hybrid message search over three years went from 93 to 215 ms at small scale and from 260 to 895 ms at full scale.

**New: one word per query is faster still.** Reef answers a single word with `In` from its index alone, so Shoal now sends one query per word in one multi-query and adds the scores up. Totals and facets of 60 searches were the same as with one query per channel. A year with more than 10,000 readable rows still goes channel by channel, because a list ends at row 10,000 (finding 20).

**New: where the scan begins.** Next to `In`, a word that is in more than a quarter of the rows of a namespace makes Reef read all of them (*read in code:* `candidate_cap`, `CANDIDATE_FRACTION = 4`), and so does a list of ids longer than a quarter. Messages are short, and no word is in more than 9% of a year. Passages of documents are long. Best of two, `shoal-documents` with 1,324 rows, limit 10,000, load average 4.2:

| Word | Rows | With `In` and 33 channels | Rows read | Without a filter | `Eq`, 33 channels, 8 in a request |
| --- | --- | --- | --- | --- | --- |
| week | 195 | 19 ms | 195 | 12 ms | 47 ms |
| crews | 477 | 2,510 ms | 1,324 | 18 ms | 46 ms |
| site | 665 | 1,614 ms | 1,324 | 25 ms | 72 ms |

A document search with "crews" in it took 4.8 s this way. Shoal asks documents once per channel again, which takes 0.3 s, and lists at most a quarter of the ids. Direction: the filter is one attribute, so check it on the postings.

**Before that,** counted on the wire, 180 searches of one person in 30 channels (60 each with words, meaning and both), 15 requests for help and 5 questions to the agent sent 5,592 BM25 queries to Reef, against 248 for vectors, because each text search is split by channel.

- Expected: below 100 ms, because the filter keeps most rows.
- What is behind it (*read in code*, `_select_keys` in `reef/text_index.py`): a filter that matches too many rows for a key list falls back to at most 4,096 postings, and above that to a scan. Only a single `Eq` condition streams the postings.
- Direction: walk the postings in score order as without a filter, and test the filter for each candidate, or keep a set of matching keys and check membership.

### 3. A second condition turns off the fast path for one condition

At full scale, the same sentence:

| Filter | Time |
| --- | --- |
| `["author_id", "Eq", "p1"]` | 40 ms |
| `["And", [["author_id", "Eq", "p1"]]]` | 10.0 s |
| `And` of `author_id Eq` and `month Eq` | 10.0 s |
| `channel_id Eq` | 45 ms |
| `And` of `In 34` and the same `channel_id Eq` | 12.0 s |
| `And` of `In 34`, author, kind and three months | 11.2 s |

A narrower filter should never be slower. `And` with a single condition means the same and takes 250 times as long.

- Direction: unwrap `And` with one condition, and otherwise let the most selective condition supply the keys and test the others on them.

### 4. Conditions on words always read every text

| Request, `In 34` | Small | Full |
| --- | --- | --- |
| Newest 20 with `["text", "ContainsAllTokens", "photos"]` | 1.0 s | 9.9 s |
| The same for a word that occurs twice (one hit at small scale) | 1.1 s | 10.3 s |
| Newest 20 with the phrase `["text", "ContainsTokenSequence", "relay mast"]` | 1.1 s | 11.2 s |
| Count with the word | 1.0 s | 16.9 s |
| Count with the word per channel | 1.0 s | 9.8 s |
| `CountDistinct` of `thread_id` with the word | 1.2 s | 10.9 s |
| For comparison: every match by BM25, limit 10,000 | 10 ms | 72 ms |

This is "newest first", "how many", every number beside a filter, and phrase search. The postings already know the answer, as the last line shows. The scan spends its time on splitting texts into words: a `Fuzzy` filter, which one would expect to cost more, took 0.9 s on 37,803 rows.

- Direction: answer `ContainsAllTokens` and `ContainsAnyToken` from the postings, and use them to find candidates for `ContainsTokenSequence`.

### 5. Results and their counts cannot come from one request

`{"rank_by": …, "aggregate_by": …}` answers `400 Specify exactly one of rank_by and aggregate_by`. No answer says how many rows matched a BM25 query. A search page needs both, so it needs a second request or every match.

**What Shoal does now.** It loads up to 10,000 matches with their channel, author, kind and month and counts them itself. That works because BM25 is fast without a scan: 2,969 matches with four attributes take 66 ms at full scale, against 60 ms for the ids alone. A search for "photos" thus carries 8,692 rows to show 20. Beyond 10,000 matches in a year there is no total (finding 20).

- Expected: counts over the matches of a text query. turbopuffer has the same rule, so this would be an addition.
- Direction: with finding 4 solved, a count with `ContainsAnyToken` beside the ranking query in one multi-query would be enough.

### 6. Vector search takes most of a second at 67,000 messages

| Request | Small | Full |
| --- | --- | --- |
| `["text", "ANN", ["Embed", "password"]]`, limit 10, no filter | 76 ms | 773 ms |
| Limit 10, `In 34` | 66 to 92 ms | 500 to 770 ms |
| Limit 100, `In 34` | 580 to 700 ms | 513 to 877 ms |
| Limit 20, one channel | 38 ms | 970 ms |
| Limit 20, `In 34`, one person, three months | 32 ms | 940 ms |

The search over three years needs three of them. Namespaces below 100,000 vectors are compared one by one (`REEF_ANN_EXACT_BELOW`). With limit 100, the small index reads all 6,750 rows because many distances are equal.

**New with a neural model:** the distances differ and those ties are gone. On the same 6,750 rows, embedding time included (17 ms, remembered by the relay): limit 10, 100 and 300 take 65, 66 and 87 ms without a filter, and 97, 126 and 210 ms with `In 34`. The permission filter, which keeps most rows, makes the search slower instead of faster.

- Direction: lower the threshold for the approximate index or keep the vectors in memory between queries, and break ties without reading the documents.

### 7. Large edits stop every other write, in all namespaces

While one request edits or deletes many rows, a post to *another* namespace waits for it, and fails after 15 seconds:

| Request on 67,764 rows (small: 6,750) | Small | Full | Slowest post meanwhile, full |
| --- | --- | --- | --- |
| `delete_by_filter` on one channel, 4,330 rows (694) | 1.5 s | 12.3 s | 12.3 s |
| `patch_by_filter` on `channel_id`, 4,438 rows (737) | 2.8 s | 17.0 s | 15 s, then failed |
| `delete_by_filter` before June, 30,771 rows (5,220) | 3.5 s | 25.0 s | 15 s, then failed |
| Schema change to `ascii_folding: true` | 5.6 s | 44.6 s | 15 s, then failed |

Searches go on, up to 1.2 s slower. Deleting a channel or applying a retention rule would stop the whole chat from storing messages.

- Expected: posting stays below 100 ms.
- Direction: split such edits into short transactions, and rebuild a text index beside the old one.

### 47. Writes to different namespaces make each other fail with "database is locked" (new)

Six namespaces of one Reef (20,000 messages), one connection each, and on each connection one request after the other for 60 seconds:
`{"delete_by_filter": ["And", [["channel_id", "Eq", "nobody"], ["ts", "Gte", "2020-01-01T00:00:00Z"]]]}`. No row matches, so nothing is deleted. Load average 5.5 on four cores.

| Namespace | Writes | p50 | Slowest | Refused |
| --- | --- | --- | --- | --- |
| Messages 2024 | 41 | 590 ms | 15.07 s | 1 |
| Messages 2025 | 18 | 762 ms | 15.09 s | 1 |
| Messages 2026 | 24 | 823 ms | 15.09 s | 1 |
| Threads | 37 | 281 ms | 10.85 s | 0 |
| Decisions | 9 | 5.54 s | 15.07 s | 1 |
| Documents | 45 | 125 ms | 15.10 s | 2 |

The six refused writes got `503 Storage unavailable`, and the log says `OperationalError: database is locked`. No single write is slow: the longest wait is not for one large request, as in finding 7, but for a turn. *Read in code:* a write opens with `BEGIN IMMEDIATE` and `busy_timeout` of 15 seconds, and SQLite lets waiting connections try again after a pause instead of keeping them in order, so one can lose every time.

**In the app.** Archive the channel with 2,702 messages and restore it. Before the change to Shoal below, 33 writes were left when the archive request returned after 3 s:

| From the start of the archive | Reef's access log |
| --- | --- |
| 1.0 s | first `delete_by_filter`, messages 2026: 984 ms |
| 2.8 s | threads 2,849 ms and records 2,859 ms, both waited for a turn |
| 6.0 s | first write to messages 2025: 6,049 ms |
| 9.7 s | first write to messages 2024: 9,692 ms |
| 12.9 s | first write to documents: 12,897 ms |
| 19.5 s | the last of 39 writes, about 500 ms each |

In the first run of the scenario set a write took up to 15 s this way, one was answered "database is locked", and a search in between missed what had been restored.

**What Shoal does now.** Search answers for waiting rows from the app database, so nobody sees the delay. Deletes, one per month before, are one per year for a channel with up to 1,000 messages in it, because each takes half a second however few rows it is about. Large work goes to Reef one write at a time. While four channels are archived at once, the slowest of six posts takes 1.9 s instead of 3.0 s and all are indexed when they return, instead of four of six.

- Expected: a write waits for those before it and no longer, and one that deletes nothing takes no write lock for half a second.
- Direction: one queue for writes inside the process. Look for the rows before the transaction begins.

### 51. BM25 scores tell about rows that the filter hides (new)

Three rows in a channel `open`, and `{"rank_by": ["text", "BM25", "pump valve"], "filters": ["channel", "In", ["open"]]}`:

| Rows in the channel `hidden` | "The pump is loud today." | "The valve is loud today." | First |
| --- | --- | --- | --- |
| None | 0.98 | 0.98 | Equal |
| 40 times "The pump of the secret site leaks." | 0.07 | 3.80 | The valve |

The rows that come back are right, but the number of texts, their mean length and the rarity of each word are those of the whole namespace. Somebody who cannot read a channel sees from the scores, or from the order alone, which words became common in it. With 20,001 messages, hidden rows with ordinary words changed 7 of 126 searches of an outsider. A filter is the only way to keep people apart inside a namespace, and one namespace per set of readable channels is not possible, because nearly everybody has another set.

Shoal therefore uses neither the scores nor the order of Reef. It takes from it which rows have a word, computes BM25 with the texts of its own database over what this person can read, and sends its own order into the fusion as a `Sum` of `Product(points, id In …)`. That needs Reef's word splitting and stemming a second time in the app. Alone, a hybrid search took 0.56 to 0.62 s (p50) after the change and 0.49 to 0.54 s before, at a somewhat higher load. One gap stays: a list ends at row 10,000 (finding 20), so with more matches in one channel and year, Reef's order decides which are missing. Direction: count over the rows that pass the filter, as an option, or take the counts with the query as finding 44 asks.

## Slow

### 8. Prefix and fuzzy search read every row

`["text", "BM25", "barome", {"last_as_prefix": true}]`, no filter: 1.05 s small, 10.4 s full. Search while typing needs exactly this. Direction: a range scan over the terms in the postings.

`["text", "Fuzzy", …]` as a filter: 160 to 180 ms per year at small scale, 1.4 to 1.8 s at full scale. `IGlob` takes 90 to 200 ms at small scale. Direction: compare the word with the distinct terms, of which there are far fewer than texts. Shoal looks for a misspelled word only when nothing else matched.

**Fixed in Reef compatibility rounds 1 to 3**, by an index of trigrams for attributes with `fuzzy`, `regex` or `glob`, which the texts of Shoal have. Newest 20 of 6,750 messages, medians of five, before and after: `Fuzzy` 68 and 7 ms, `IGlob` 92 and 6 ms, a count with a `Regex` and the permission filter 86 and 11 ms. 400 random patterns gave the same rows and counts as reading every text. In Shoal a search for a ticket number takes 59 ms instead of 504, one with a star inside a word 36 instead of 259. The spelling check now asks every year instead of only the newest. The price is paid when writing: a fresh index of 24,729 documents takes 19 s instead of 13, and the database has 365 MB instead of 291.

**New:** a spelling check needs one such query per word. Over 193 records and 1,324 document passages, sent as a multi-query per namespace, one word takes 206 ms, three words 0.54 s and four or more 0.73 s (medians of 2 to 7 requests). It is the slowest part of the help that needs no chat model, slower than its vector searches.

**New, with a chat model:** over 11 calls on documents the check took 322 ms (p50) and 850 ms (p95), the slowest single request of the help there too.

### 9. Highlight reads every row

BM25 with limit 20 takes 7 ms (full: 17 ms), with `{"snippet": ["Highlight", "text"]}` 1.1 s (full: 10.2 s). Asking only for 20 known ids with `["id", "In", ids]` does not help: 1.2 s and 11.9 s. Direction: rank first, highlight the rows of the page. Shoal asks for the rows of a page, one request per year, 100 to 200 ms each. While more than two searches run it marks the words itself.

### 10. One result per thread or document reads every row

`"limit": {"total": 20, "per": {"attributes": ["thread_id"], "limit": 1}}` with BM25: 1.1 s, full 10.4 s. Per document over 577 passages: 2.3 s, over 3,039: 13.5 s. Direction: walk the ranking and skip groups that are full. Shoal asks for more rows and removes repeats.

### 11. Any formula around BM25 reads every row

With `In 34`: a boost for recent messages (`Sum` with `Decay`) 1.3 s, full 15.4 s; a boost for decisions (`Product` of 3 and a condition) 1.2 s, full 15.0 s; a boost for the exact phrase 2.4 s, full 26.3 s; `Fuzzy` inside the ranking 1.1 s, full 7.8 s. Direction: compute the formula for the rows that BM25 finds, plus those that the other parts alone can lift onto the page.

### 12. Queries in one multi-query share no work

Four counts with the same filter on different attributes: 4.2 s, full `503` after 30 s. One of them takes 1.0 s and 9.8 s. Hybrid search as BM25 and ANN in one request: 83 ms, full 17.2 s because of finding 2. Direction: evaluate equal filters once per request.

**New, with a chat model: embeddings are shared, and that works well.** Three new texts against the document passages take 1,046 ms and three provider requests as three requests, and 421 ms and one provider request as one multi-query (medians of 8). With known vectors it is 221 and 153 ms. The help of Shoal does not use this yet.

### 13. Changing one text option rebuilds the text index inside the request

`ascii_folding: true` on 67,764 rows takes 38.5 to 44.6 s, 5.6 s on 6,750. Clients with a shorter timeout see a failure although it goes on. The index status always says `up-to-date` (*read in the compatibility notes*). `fuzzy`, `regex` and `glob` are switched on in 11 to 22 ms, and their first query takes 0.5 to 1.0 s at full scale. Direction: rebuild in the background and report it.

### 14. Counting per attribute grows with the namespace

| Request, `In 34` | Small | Full |
| --- | --- | --- |
| Messages per person | 48 ms | 406 ms |
| Messages per person and month | 68 ms | 548 ms |
| Messages per day with `DateTrunc` | 111 ms | 830 ms |
| `CountDistinct` of `author_id` | 54 ms | 510 ms |
| Threads per participant (array) | 54 ms | 722 ms |
| Threads without one participant (`NotContains`), newest 20 | 57 ms | 614 ms |
| Order by `reply_count`, then `ts` | 122 ms | 812 ms |

The first two are on screen as soon as the search page opens, once for each year, 1.0 to 1.25 s together for one year. This is now among the slowest waits of the app at full scale. Direction: count from the attribute index.

### 15. Writing in batches slows down while someone searches

5,120 messages in batches of 256: 348 rows per second at small scale and 169 at full scale while one client repeats a search, against about 1,000 without (index run). A batch took 0.6 s and 1.4 s. The search went from 14 to 66 ms (p95 114 ms) at small scale. See finding 1.

### 27. An embedding provider that is slow, busy or behind a proxy (new)

Measured against a stand-in for the provider that fails on purpose, and with `openai/text-embedding-3-small` on OpenRouter, which answers a single text in about 300 ms. While a write waits for the provider, searches and other writes stay fast, and a failed write leaves no partial rows.

| Problem | Measured | Direction |
| --- | --- | --- |
| Proxy settings are ignored (`ProxyHandler({})` in `reef/models.py`). Shoal ships `npm run embedding-relay` for it | A request to OpenRouter fails in 0.03 s, other clients on the machine reach it | Honour the proxy variables |
| One failed provider request discards the whole write | 256 rows in 8 requests, one answers 429 or 500: nothing is stored, and a retry embeds all 256 again. Whole index, every 8th request failing: 14 writes repeated, 111 s. With a relay that repeats parts of 64 and skips equal texts: 42 failures, none reached Reef, 72 s | Retry the failed part |
| The reason is lost | The provider's "DEGRADED function cannot be invoked" arrives as `502 Model request failed`, also in the log. A wrong key looks the same | Pass on status and message |
| The time limit is fixed at 15 s | A hanging provider takes 45 s for a search over three years | A setting |
| The same query text is embedded for every request | One search over three years makes three provider requests, repeating it three more. With the real provider that is 913 of 1,444 ms (p50 of 60 hybrid searches). A relay that remembers the text brings it to 326 of 818 ms. A client that embeds the text once can pass the vector with the attribute `embed_text`: same rows and distances as with `["Embed", text]` (one query compared). It then has to know the model and the key, which embedding in Reef was meant to spare it | A small cache |
| Equal texts are embedded one by one | 23,982 rows hold 9,993 different texts. Reef sent all of them, 430,508 tokens. Leaving out repeats (within the last 5,000 texts) took 345,847 tokens, and the index run 70 s instead of 89 s | Send each text once |
| BM25 and ANN in one multi-query fail together | 429 or 502 for both, although BM25 needs no provider | An error per query |
| A row written again with the same text is embedded again | 256 unchanged rows, 256 embeddings | Compare the text first |
| Every provider request opens a new connection (*read in code*) | Not measured | Keep connections open |

**What Shoal does now.** `npm run embedding-relay` stands between Reef and the provider. It uses the proxy, repeats failed parts within Reef's 15 s, remembers 5,000 vectors and logs the provider's message. With the real provider, none of the 102 writes of either index run failed, and one of about 3,000 later requests did and was repeated.

### 30. Patching a row takes as long as embedding it again (new)

6,750 rows, 250 per request, `local/hash-v1`, on a busy machine, so only the proportions count:

| Request | Time |
| --- | --- |
| `{"patch_rows": [{"id": "m10000", "revision": 2}, …]}` | 183 to 264 ms |
| `patch_rows` with nine attributes, without the text | 185 to 253 ms |
| `upsert_rows` with the text, so with new vectors | 212 to 214 ms |
| `patch_rows`, 500 rows | 356 to 405 ms |

A rebuild that kept all 24,475 vectors took 113 s, with comparing and searches beside it, and a fresh index of the same rows 29 s. Keeping vectors saves the calls to a paid model, not time. Making a branch of 6,750 rows took 673 and 791 ms, and deleting it 709 and 879 ms. Direction: write only the changed attributes of a row.

### 31. Reading on after a row, and long lists of ids (new)

- A page by time goes on after the last row with `["Or", [["ts", "Lt", t], ["And", [["ts", "Eq", t], ["id", "Gt", i]]]]]`. With `In 34` that takes 101 ms, and `["ts", "Lte", t]` alone 30 ms. Direction: take the range from an `Or` whose parts are on the same attribute. **Fixed in Reef compatibility rounds 1 to 3:** the first form takes 8 ms, where it read every row in 90 ms before, and Shoal no longer puts the second in front of it.
- `["id", "In", ids]` reads the namespace from 1,025 ids on, or when the ids are more than a quarter of the rows. Shoal sends at most 1,000.

### 32. What the detours around findings 4, 8, 9 and 11 cost (new)

Search has boosts, phrases, prefixes and highlights since. Medians of three on 6,750 rows, `In 34`:

| Wanted | In one request | What Shoal sends instead |
| --- | --- | --- |
| `Sum` of BM25 and a boost for decisions | 1,156 ms (BM25 alone 27 ms) | The scores of a first search as `Product(score, id In …)`, 54 ms |
| `ContainsTokenSequence` | 990 ms | The same on 300 ids that match by words, 72 ms |
| `ContainsAllTokens` with `last_as_prefix` | 1,014 to 1,204 ms | A `Regex` in front of it in the same `And`, 88 to 131 ms |
| `Highlight` for 20 known rows | 99 to 127 ms, and 71 ms for one row | One request for each namespace of the page |

The last line differs from finding 9, which measured 1.2 s for 20 known ids. That a `Regex` makes a token filter ten times faster shows that the order of the conditions matters and the cheaper one is not tried first.

## Missing

### 16. The text of a message cannot be changed with a patch

`{"patch_rows": [{"id": "m1", "text": "…"}]}` answers `400 cannot patch embedding source 'text'`. Redacting a message needs its whole row again (8 to 14 ms, gone from search 4 to 7 ms later). Direction: embed the new text during the patch, or name the alternative in the message.

### 17. No groups by month

`["DateTrunc", "month", "ts"]` answers `400 Invalid date expression unit`. The SDK allows second, minute, hour and day only, so this is a limit of the interface. Shoal stores a `month` attribute. The message could list the units.

### 18. No order for groups

`order_by` is rejected, and `limit: 5` returns the first five groups by key, not the five largest. "Busiest channels" needs every group. The SDK has no option for it either.

### 19. One request cannot search several namespaces

A year per namespace means one request per year. One word over three years takes 65 ms in sequence and 224 ms together at full scale. A sentence takes 32 s in sequence, and together it ends in `503` after 30 s. turbopuffer has no such request either, but there the requests can run together. A multi-query accepts 16 queries of one namespace; 17 answer `400 Query requires more than 16 slots`.

**New, with a chat model:** the model puts an unsure text into several searches, and each goes to several namespaces. One help takes 19 requests (p50): 1.5 s in Reef and 1.1 s for embeddings, of 5.3 s in all. The model itself takes 0.8 s. A question that nobody can answer took up to 36 requests.

### 20. Results end at row 10,000

`offset: 10000` answers `400 offset must be an integer from 0 to 9998`. Up to there, offsets cost little (293 ms at 9,900, full scale). Reading a whole channel needs a condition on `ts` instead.

### 29. Nothing in Reef says which results are close enough (new)

Shoal combines words and meaning, and with a neural model it has to decide when neither found anything. It does all of that itself, because of three limits:

- **Fusion for one namespace only.** Reef can merge the ranked lists of one multi-query itself, with reciprocal rank fusion and a weight per list (`rerank_by: ["RRF"]`). Shoal merges in the app, because its messages lie in one namespace per year, and because it weighs every text match by how many words of the query it contains. For each hybrid search over three years Reef therefore sends 100 neighbours and up to 10,000 text matches per year, of which the page shows 20.
- **No limit on the distance.** A vector search always returns `limit` rows. "swimming lessons for toddlers" gets 100 of them. There is no filter on `$dist`, so every search for help loads rows only to drop them. The limits that Shoal uses come from its own calibration (`npm run eval:closeness`): the nearest record lies at a cosine distance of 0.60 or more for 24 texts about things nobody wrote about, and below 0.58 for 90 % of 60 descriptions of real things.
- **General passages are near everything.** For 175 questions and descriptions the nearest *wrong* document has a median distance of 0.54, and the right one 0.44 (24 cases), with a wide overlap. A score that takes into account how near a row is to all queries would need the vectors in the app.

**New, with a chat model: a distance limit cannot tell a model when to go on searching.** For a question about a report on blind people using the app, six hits were within the limit, all unrelated, and the report was not among them. A question about the weather got one such hit, one about a secret device three. The model took the first list as the whole truth and gave up, so Shoal now makes it search again before it may say no. That costs a round trip when the first no was right.

- Direction: a `max_distance` for vector queries.

### 33. A copy cannot be filtered (new)

`{"copy_from_namespace": "Y", "delete_by_filter": […]}` answers `400 Expected a standalone copy request`. When somebody adds a key for private channels, the rebuild copies a whole year into the encrypted namespace and then deletes the public rows. An export of single channels was built this way and removed again: until the second step was done, the copy held all channels of the year, and it stayed like that when the app stopped in between.

### 34. Recall does not know generated vectors, and is slow through the SDK (new)

- `POST …/_debug/recall {"num": 5, "top_k": 10}` samples only an attribute named `vector`. With vectors from `embed` it answers `400 No vectors to sample`. With `rank_by`, `num` must be 1, and `["embed_text", "ANN", ["Embed", "text"]]` answers `400 expected finite number`. Shoal reads ten vectors of each namespace and sends a request for each.
- The SDK asks for an operation, gets `202` in 6 ms, looks at once and a second later. A call takes 1,027 ms, of which Reef works 18 ms. Measuring 22 rows in six namespaces took 23.7 s. With `headers: { prefer: null }` Reef answers in the same request, and 11 rows take 0.12 s. A copy has the same wait, about a second for each namespace.

Direction: sample any vector attribute, and wait a few milliseconds for the result before answering `202`.

### 35. What is decided when a namespace is made stays (new)

- **Precision.** `embed: {"dtype": "f16"}` on an attribute with 32 bits answers `400 Cannot change attribute embed_text type from [512]f32 to [512]f16`. A branch does not help, so all texts are embedded again. `i8` is refused for generated vectors and allowed for others.
- **Encryption.** On a namespace that exists: `400 Set layout on creation or copy into a new namespace`. `create_namespace: true` without rows needs the vector attribute and `id` in the schema, otherwise `400 Vector attributes must be configured at namespace creation`. A copy with `dest_encryption` keeps the vectors, and Shoal uses it. Sending the same setting again is fixed in Reef compatibility rounds 1 to 3; another key still gets a 400. Shoal needs neither, because it sends the setting only when it creates a namespace.

### 36. No request for a backup (new)

`python -m reef.backup --output FILE` works only on the machine with the database file, and no answer tells when the last backup was made. The button in Shoal therefore works only there.

### 37. Merging by places hides the places (new)

Next to what finding 29 says about `RRF`: its `weights` are per list, not per row, so Shoal cannot weigh a text match by how much of the query it covers. `$dist` is the fused score, and the place of a row in each list is not in the answer. To tell people why a result is where it is, Shoal computes the second place back from the score. Rows that are ordered by an attribute have no score at all, so two namespaces can only be merged if the ordering attributes are requested too.

### 38. Reranking sends every text to the client (new)

`rerank_by: {model, query, attribute}` answers `400 Reranking requires projecting the scoring attribute in every query` unless the text is in `include_attributes`. Shoal requests it and drops it. The model itself is fast, 8 ms for 50 rows. Direction: read the text without returning it.

## Awkward

### 21. A misspelled attribute in a filter is no error

`["chanel_id", "Eq", "c1"]` returns 0 rows and status 200. The same mistake in `include_attributes` or `group_by` answers `400 Unknown attribute`. In a permission filter with `Not`, such a mistake would let rows through. Expected: 400 in every place, or a warning in the answer.

### 22. Error messages that do not say what to do

| Request | Answer | Better |
| --- | --- | --- |
| Date condition with `last week` | `Invalid isoformat string: 'last week'` | Name the attribute and the expected format |
| `rank_by` on an unknown attribute | `body must have full_text_search enabled` | `Unknown attribute 'body'` |
| Number for `channel_id` | `Expected string value` | Name the attribute |
| `{"max_edit_distance": 1}` for `Fuzzy` | `Fuzzy requires max_edit_distance thresholds` | Show `[{"min_query_chars": 6, "distance": 1}]` |
| `Fuzzy` with one edit from 4 letters | `Invalid Fuzzy threshold order or minimum` | Name the rule: `min_query_chars` must be at least three times `distance + 1` |
| New: a ready vector for a text that Reef embeds itself, `["text", "ANN", [512 numbers]]` | `query vector dimension does not match stored vectors`, although it does | Say that the vectors belong to the attribute `embed_text`, which only the schema names |
| Timeout | `Query exceeded the REEF_QUERY_TIMEOUT_SECONDS limit; narrow the filters or ranking` | Say that the query read every row, and why. Narrower filters do not help (finding 3) |

Good ones: unknown query options, unknown operators and limits are named exactly.

### 23. Nothing tells a developer that a query will scan

`exhaustive_search_count` is 67,764 for a newest-first query that takes 50 ms and for a BM25 query that takes 10 s. Direction: report the plan, for example `index` or `scan`, in `performance` or in `explain_query`.

### 48. A word that is rare in one namespace outweighs a match in another (new)

BM25 counts texts per namespace, and Shoal has one for each year. The first message of a new year, "The pump is back", searched with "pump", scores 0.29 in its namespace of one row. The same text in a year with 6,750 rows scores 9.74. So in January everything new comes last. It is finding 44 without encryption. Shoal computes the scores again with texts from its own database, see finding 51. Direction: as in finding 44.

### 49. Vectors for one text cannot be asked for once and used in several namespaces (new)

A search by meaning over three years sends the same text with three requests, and Reef embeds it for each. Within one multi-query it does so once (finding 12), but a multi-query has one namespace. With `local/hash-v1` this costs nothing. With a provider it is three calls, unless the relay of Shoal remembers the vector. The search takes a vector instead of a text, but no request returns the vector of a text. Direction: an endpoint for it, or a cache inside Reef.

### 50. An idle connection is closed after five seconds without a word (new)

Reef's server closes a connection after five idle seconds (the default of uvicorn, *read in code*: `reef.ts` sets no other) and does not say so in a `Keep-Alive` header. The SDK keeps idle connections for 60 s. Twice a request went out as its connection was closed and failed with `other side closed`: in the access log the last request on that connection may have ended at 19:44:50.096, and the failed one followed one that ended at 19:44:55.061. The timing fits, but 160 pauses of about five seconds did not bring it back. Shoal now gives up idle connections after three seconds and repeats a read whose connection was cut. Direction: `timeout_keep_alive` above a minute, or the header.

### 24. Overload gives no hint when to try again

`429 Server query concurrency limit reached` came without a `Retry-After` header (*read in code and in the compatibility notes*). The SDK then retries by its own schedule, which adds load.

### 25. The database is four to twelve times the size of the data

Small: 268 MB for 61 MB of logical size. Vectors take 112 MB, documents 99 MB, text and attribute indexes about 50 MB. The stored documents contain every vector a second time, as a JSON list of numbers, which is most of their size. With 1,024 dimensions the database grows to 673 MB. **New:** with 512 dimensions of a neural model it is 416 MB, because its numbers have more digits as text than word counts: documents take 247 MB, the vectors themselves still 112 MB. Full: 2.6 GB with 512 dimensions. Direction: keep vectors only in their own table. After 67,764 rows were copied, the file had grown by 0.7 GB; the space was given back later.

### 26. Memory

Reef used 390 to 440 MB at small scale under load and 830 to 1,050 MB at full scale, and 130 MB after a start and a few searches. Four people keep about three cores busy (finding 1).

### 28. The SDK

The types cover everything the probes send except the month unit. `namespace.write` retries six times even with `maxRetries: 0` on the client (found while building the app), so a failing write takes long to surface.

### 39. Highlights that miss or cut words (new)

| Case | Result | What Shoal does |
| --- | --- | --- |
| Query "resume deja", text "résumé déjà vu" | Only "déjà" is marked, although both words match | Nothing |
| `Fuzzy` "barometr", text "barometers" | The letters "baromete" are marked | Widens it to the whole word |
| `["text", "Glob", "*x*"]` or `Regex` in `rank_fragments_by` | 400 | Marks these itself |

### 40. A prefix is stemmed like a whole word (new)

`["text", "ContainsAllTokens", "story", {"last_as_prefix": true}]` does not find "storyboard", because "story" becomes "stori". The unfinished last word should stay as it was typed. Shoal leaves a final y away.

### 41. `limit.per` treats rows without the attribute as one group (new)

One result for each `thread_id` returned one of 4,273 messages that are in no thread. Shoal stores `conversation_id`, which is never empty. Direction: say so in the documentation, or count each such row on its own.

### 42. `explain_query` always describes a scan (new)

Every plan says `SQLite snapshot scan (N rows) -> Filter -> Exact ranking -> Project`, for BM25 and vectors alike, also when an index answered. It is the place where a developer would look for what finding 23 misses.

### 43. Missing types in the SDK (new)

`embed.dtype` is not in `AttributeEmbedConfig`, and the limit of a fused multi-query has only `total`, although `{total, per}` works. Both need a cast.

### 44. BM25 scores of two namespaces cannot be compared (new)

`{"rank_by": ["text", "BM25", "budget"], "limit": 1}` for the same text, "The budget is approved.":

| Namespace | Score |
| --- | --- |
| 2 rows | 0.69 |
| 1,001 rows | 8.18 |

Rows of private channels need a namespace of their own, because encryption belongs to a namespace (finding 35). Merged by score, they sank below weaker public messages. `rerank_by: ["RRF"]` does not help either: it fuses inside one namespace, so each has a first place (finding 19). Nothing in the answer tells how many rows contain a word or how long the texts are. Shoal asks for each word by itself and computes BM25 again with texts from its own database, over what the person can read (finding 51). Direction: accept the row count, mean length and document frequencies with a query, or report them, or rank over several namespaces in one request.

### 45. Leaving a word out reads every text (new)

6,703 messages of one year, median of five:

| Request | Time |
| --- | --- |
| `{"aggregate_by": {"n": ["Count"]}}` | 5 ms |
| The same with `"filters": ["Not", ["text", "ContainsAnyToken", "gateway"]]` | 1.2 s |
| The same with `["Not", ["text", "ContainsTokenSequence", "gateway firmware"]]` | 1.7 s |
| `{"rank_by": ["ts", "desc"], "limit": 20}` | 12 ms |
| The same with `["Not", ["text", "ContainsAnyToken", "gateway"]]` | 1.9 s |
| `{"rank_by": ["text", "BM25", "gateway"], "limit": 100}` | 8 ms |
| The same with `["Not", ["text", "ContainsAnyToken", "firmware"]]` | 35 ms |

It is finding 4 from the other side: the text index knows the 87 rows with the word, and all others are the answer. Next to other words Shoal checks the exclusion only on their matches. Direction: subtract the posting list.

### 52. Leaving out a pattern or a phrase reads every text (new)

6,750 messages of one year with a Reef that has the trigram index, median of seven:

| Filter of `{"aggregate_by": {"n": ["Count"]}}` | Alone | Inside `Not` |
| --- | --- | --- |
| `["text", "Regex", "(?i)\\bbaromet"]` | 6 ms | 76 ms |
| `["text", "Glob", "*needs*"]` | 7 ms | 79 ms |
| `["text", "Fuzzy", "barometr", {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}]` | 7 ms | 72 ms |
| `["text", "ContainsTokenSequence", "gateway firmware"]` | 4 ms | 189 ms |
| `["text", "ContainsAnyToken", "gateway"]` | 3 ms | 7 ms |

Sorting by time with a limit of 20 and counting per channel take as long. `x-reef-plan` says `scan` for the first four inside `Not`, although the index finds the few rows to leave out. Only a search like `-report.pdf` or `-"alert page"` without other words needs this, because next to other words Shoal checks their matches. The time grows with the namespace. Direction: find the matches as without `Not`, and subtract them, as Reef does for words.

### 46. A long `NotIn` on ids is slow (new)

`{"aggregate_by": {"n": ["Count"]}, "filters": ["id", "NotIn", [...]]}` on the same 6,703 rows takes 56 ms with 20 ids and 6.9 s with 5,000. Shoal needs it while removed rows wait to be deleted. It writes `Not` around the condition of the removal where there is one, and lists ids only for single messages. Direction: look ids up in a set.

## The interface on top

The scenario suite (`npm run demo`) shows what these findings mean for a person. Its results are in [demo/RESULTS.md](demo/RESULTS.md) for both scales, with the slowest waits and the requests behind them, and the film of that run was replaced by [a newer one](demo/shoal-setup-and-walkthrough.mp4) with other scenes. Before Shoal avoided findings 1, 2 and 5, one wait in twenty at full scale took longer than 8.7 s and the slowest took 39.1 s. Now it is 2.2 s, and the slowest are searches without words, which count every message of every year (finding 14).
