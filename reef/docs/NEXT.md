# What to do next

Written on 25 December 2026 by reading the code, documents and logs at Reef commit `cc8aa0f` and Shoal commit `1f0b2eb`. Nothing was run for it. Paths start at the repository root. Sizes: S is about an hour of one agent, M half a day, L more.

**Correction by the lead engineer, 25 December.** Task 1 is already done: both branches are on the remote (`cc8aa0f`, `1f0b2eb`), and the automatic checks ran on `cc8aa0f` and passed, the image job included. What is left of task 1 is the 20-minute limit of the job `verify`, which is close (the last run took 13 minutes). Section 5's first and eighth points are answered by this.

**State on 25 December, after the parallel run.** Task 2 is done (whole suite on that tree: 2,936 passed, 0 failed). Task 3 is done: Python SDK 3.5.0 and TypeScript SDK 2.16.0 pass all 121 comparisons; 3.5.1 needs a change in the comparison harness first; two differences are recorded in `reef/COMPATIBILITY.md` (deleting a missing namespace answers 200, not 404; the SDK helper `decode_vector` with a type other than float32 reads Reef's vectors wrongly). Task 6 is done except the merge. The speed comparison is in `reef/docs/reports/r10/final/latency.md`. Left: what tasks 4 and 5 list as open below, then the merge, then task 7.

**State after the final checks on `f63121a`, 25 December.** The complete `scripts/verify.sh` is green: 2,965 passed, 1 skipped, Lean, 121 of 121 with Python SDK 3.5.0, and the TypeScript SDK 2.16.0. 207 locked responses are equal, 228 kills lost no acknowledged write, and upgrade, restore and way back at 2.8 GB changed 0 of 40 answers. The [long gates](reports/r10/final/long-gates.md) were not green. They found two defects, neither a wrong row nor lost data, which are fixed in the commit after the checks: an invalid filter inside a score formula answered 500 instead of 400, and a query out of time could answer 503 with the text "Storage unavailable" instead of the one about the time limit. The checks have not run again as a whole on that later commit. Numbers and pages are in [VERIFICATION.md](../VERIFICATION.md#last-results).

**Clean-up and formal models, 25 December.** Comments are gone from the code except upstream fixes, lines with a URL and directives for tools; `reef/tests/test_no_comments.py` and `shoal/apps/web/lib/no-comments.test.ts` keep it so. Twelve formal models with a comparison were added, eleven for Reef and one for the permissions of Shoal. `python -m scripts.check_models` runs all of Reef's, and `npm run verify:scope` that of Shoal. [VERIFICATION.md](../VERIFICATION.md#coverage-of-every-module) says for every module what is modelled and what is not, and lists [what the models found](../VERIFICATION.md#findings-of-the-models). No finding is fixed yet. Decide first about the schema that a key with only `write` can read, and about ties in rank fusion. The advice below to freeze the proofs was written before this round.

**In short.** Reef has enough features for one team on one server. Stop adding. Five tasks finish it, and one finishes Shoal. One more, after the merge, tells you how large Reef may grow. Rounds 6 to 12 of the plan are struck.

**Why you keep finding issues.** Reef's code grew from 10,271 to 18,869 lines in about 38 hours, and its tests from about 12,000 to 30,000 lines. Every round added code faster than it could be proven, so every review had new code to find something in. The findings have become small: the two reviews of Round 5 found no wrong answer, no lost data and no crash. They stop when the adding stops. A general review of 19,000 lines will always find something, so do not order another one.

## 1. The short list

| # | Task | Size | Needs your yes |
| --- | --- | --- | --- |
| 1 | Put the work in a safe place and let the automatic checks run | S | yes |
| 2 | Cut what nobody needs, and keep one list of open work | M | |
| 3 | Try the SDK versions that a new user installs today | S | |
| 4 | Dress rehearsal: run Reef as the README says, with a real database, for a night | M and a night | |
| 5 | Run every long check once on the final commit, then merge | S and hours of machine time | yes |
| 6 | Finish Shoal, then stop | M | |
| 7 | After the merge: find out how large a namespace may be | M and hours of machine time | |

Tasks 2, 4, 5 and 7 follow one another. Tasks 3 and 6 can run beside them. More than three agents at once do not help.

### Task 1. Put the work in a safe place

* **What.** Push the branches `reef-improvement-plan` and `shoal` without merging them. They contain the release too, so the remote's `master` stays as it is. Before that, raise the 20-minute limit of the job `verify`. The suite alone took 14 minutes, and the job runs more than the suite.
* **Why.** By this repository's own record, 44 commits are on no remote: the whole improvement plan and all of Shoal. One broken disk loses them. The push also starts the automatic checks on this code for the first time. One of them builds and starts the container image, which nobody has managed so far: the last try ran out of disk space (`reef/docs/history/INDEPENDENT-REVIEW-3.md`).
* **Where.** `.github/workflows/reef.yml`, git.
* **Done when.** Both branches are on the remote, and the jobs `verify` and `docker-smoke` have finished. What fails there goes into task 4.
* **Against it.** The checks will probably find something. An image that fails now costs less than one that fails on the day of the merge. Check first who can read the remote. I searched the unpushed changes for common key formats and found none.

### Task 2. Cut what nobody needs, and keep one list

* **What, in the code.** Remove shadow comparison, the automatic adjustment of approximate search with its trials, `date-units`, `REEF_WRITE_BATCH` and the unused function `tokenize_positions`. Turn `REEF_SHADOW_PATHS` into one emergency setting that takes the same 26 names and switches a faulty read path off. Today the only such switch is `REEF_INDEX=0`, which makes every query read every document.
* **What, in the documents.** Make this file the only list of open work. `reef/HANDOFF.md` and `reef/VERIFICATION.md` still say that the suite is not green, but it passed on `a65c5c5`. Mark `reef/docs/IMPROVEMENT-PLAN.md` and `reef/docs/SINGLE-INSTANCE-ROADMAP.md` as closed. Move the old plans, reviews and the reports `r2` to `r9` to `reef/docs/history/`. Add two things to the README: `write` keys may now delete namespaces, and how to find a namespace whose index never gets built (B5-3).
* **Why.** The long checks must run before the merge anyway, so a cut now needs no extra proof. After the merge every removal needs a notice to users. The automatic adjustment is the one feature that changes answers by itself while the server runs. It is on by default and causes the open findings B5-4 and B5-5. It is also too slow to help you: it waits for 20 samples and takes one from every 1,000 approximate searches. At 1,000 such searches a day that is 20 days. Sampling ten times as often raised the slowest 1% of other searches from 293 to 427 ms.
* **Where.** In `reef/reef/`: `sampler.py`, `ann.py`, `worker.py`, `metrics.py`, `api.py`, `attributes.py`, `aggregate_expr.py`, `text.py`. Also their tests, `reef/README.md`, `reef/COMPATIBILITY.md` and `reef/compose.yaml`. Shoal's index page reads one of the metrics (`shoal/apps/web/lib/status.ts`).
* **Done when.** A search for the removed names finds nothing outside `reef/docs/history/` and this file, and the whole suite passes.
* **Against it.** A cut shows no benefit and can break something. If it takes more than half a day, switch the automatic adjustment off by default and go on.

### Task 3. Try the newest SDKs

* **What.** Run the 121 SDK comparisons and the README's examples with the newest Python and TypeScript SDKs. Let the server keep idle connections longer than the SDKs do, which is one option in its start command.
* **Why.** Compatibility is your first goal, and the checks use Python SDK 3.2.2 and TypeScript SDK 2.14.0. Newer ones exist. `order_by`, for example, came with 3.5.0 and 2.16.0, so these checks have never sent it through an SDK. The server closes idle connections after 5 seconds, and the TypeScript SDK keeps them for 60. Shoal saw two cut requests (finding 50 in `shoal/REEF-FINDINGS.md`) but could not repeat them in 160 tries.
* **Where.** `reef/requirements-dev.txt`, `reef/scripts/compat.py`, `reef/scripts/compat_node.py`, `reef/Dockerfile`, the start command in `reef/README.md`.
* **Done when.** Everything passes, or each difference has a row in `reef/COMPATIBILITY.md`. A request over a connection that was idle for 30 seconds succeeds with both SDKs.
* **Against it.** It will probably pass. It is a small task, and a surprise here would meet every new user on the first day.

### Task 4. Dress rehearsal as the operator

**Status, 25 December: done except for the container and the night** ([page](reports/r10/final/rehearsal.md)).

* Done, with the direct start command and a database of 2.8 GB with 238,000 documents: backup, upgrade, restore and way back (0 of 40 answers different), stop and kill under load (no acknowledged write lost), a full disk (no document lost, reads go on). `compose.yaml` now sets `REEF_QUERY_MEMORY_BYTES` to 32 MiB, because the worst query from four clients took 5.1 to 5.7 GB without it and 1.2 GB with it. The README is corrected.
* Not done: anything in a container, because this machine has no Docker engine, so `mem_limit`, the health check and the volume were tried only by the remote job on `cc8aa0f`. The night under load was not possible here either; ten minutes levelled off at about 800 MB, which cannot show a slow leak.
* Found while the 507 message was corrected: on a disk without a free byte the server does not start again. The README warns of it. It is not fixed.

* **What.** Do once, for real, what the README tells an operator to do. Use the container and Shoal's database of 200,000 messages (2.6 GB, written by the release).
  1. Back up, upgrade, compare answers before and after, restore into an empty volume, and go back to the release.
  2. Stop the server under load, kill it once under load, and fill the disk once.
  3. Send the worst query, one that reads every document, from four clients at once. The container must survive. Set `REEF_QUERY_MEMORY_BYTES` in the Compose file from what you see. That limit exists but is off today.
  4. Leave it for a night under Shoal's load. Memory, write-ahead log, database size and the queue of background jobs must level off.
  5. Put a small database written by the release into the tests (finding A-3).
* **Why.** This is your goal as one test: can one person depend on one instance? The parts were tested alone and mostly on small data. The whole was never tried. The Compose file was never started, going back to the release was tried on small test databases only, and nothing has run for a night.
* **Where.** `reef/compose.yaml`, `reef/Dockerfile`, `reef/tests/`, the README sections on upgrades, backup and sizing. It needs a host with a running Docker engine and free disk. I found no running engine on this machine. Without such a host, let the job `docker-smoke` prove the image, and do the rest with the start command from the README.
* **Done when.** One page with commands and numbers is in `reef/docs/reports/`, the README is corrected from it, and no step was needed that the README does not have.
* **Against it.** It will find things. Fix only what stops an operator. Write the rest into the README's limits.

### Task 5. Final check, then merge

**Status, 25 December: the checks ran on `f63121a`; two were shortened, and the merge is open.**

* Done: [`verify.sh`](reports/r10/final/verify.md), locked responses, [kills, upgrade and way back, the suite with body format 2](reports/r10/final/kills-upgrade-format2.md), all harness modes with 300 requests, and the [speed comparison](reports/r10/final/latency.md) (on `cc8aa0f`).
* Shortened: the old-against-new comparison ran with 5,000 requests for each family and profile on one seed and 1,000 to 1,500 on two more, not 20,000 on three. The fuzz campaign ran on two seeds at reduced length.
* Not green: the sequence and concurrency fuzzers failed on every fresh seed. The [report](reports/r10/final/long-gates.md) points to the tests, which do not know the background worker and the build of text options beside the old ones. It calls a product fault unlikely, not excluded. The tests were repaired in the commit after it: they now wait for the worker and record the switch of text options as a commit of its own. Both passed on the fresh seeds 9901 to 9904 at the default length of `scripts/fuzz_campaign.sh`. The seeds that failed before were not repeated.
* Open: `verify.sh` on the commit that is merged, since code changed after `f63121a`; then the merge, the tag and the root `README.md`.

* **What.** Freeze the code. Run every long check once on that exact commit (list in section 2). Compare the speed with the release on an idle machine. Merge Reef, tag it, and update the root `README.md`.
* **Why.** Until then the released version is the slow one. It needs 16 seconds to count the messages with a word among 68,000; the branch needs 23 ms. The suite has not run on `cc8aa0f`, and the long checks have not run on the final code.
* **What may stop the merge.** Only a wrong answer, lost data, a crash, or a common query that became both 20% and 50 ms slower than the release. Everything else goes into the README's limits. Look at `bm25_word`, `bm25_sentence` and `group_array_in34`: their later figures are higher than the release's, but they were taken on a loaded machine.
* **Where.** `reef/scripts/verify.sh`, `reef/scripts/fuzz_campaign.sh`, `reef/VERIFICATION.md`, `README.md`.
* **Done when.** `reef/VERIFICATION.md` names the commit and the result of each check, `master` holds Reef, and the tag exists.
* **Against it.** The checks found no wrong answer so far. But the code changed after they ran, and task 2 changes it again. One run on the final commit is what makes "tested" true.

### Task 6. Finish Shoal, then stop

* **What.**
  1. Commit the two films. Both were recorded today with the neural model. The walkthrough passes 41 of 44 steps, so use it as the proof. One miss is a mistake in the check. The other two follow from a rule in Shoal's README: private texts are not sent to the provider, so search finds them by their words only. The other film types eleven questions and finds 5 at the first try. Link it beside the first with that number. Record no more.
  2. Run the unseen set (`shoal/eval/hard3`) once with the neural model, before anyone changes the code for it. By the cost of earlier runs it stays well under a dollar.
  3. Fix three defects, each with a test:
     * A quoted phrase on the memory page finds something without the phrase (h6-17).
     * Asked about a channel that the person cannot see, the agent answers with a similarly named public one (h6-22).
     * A thing that never happened brings up to 20 results and a total of up to 2,158 (h5-17 to h5-22), and 20 results with the neural model too. Say that nothing was found, and show the nearest results only on request.
  4. Delete the figures marked "to be re-measured" (16 in the README) instead of measuring them.
  5. Merge Shoal after Reef.
* **Why.** Shoal's job is to show that a real application can depend on Reef. The first run (76 of 117 searches and 28 of 92 answers right) used word counting instead of the neural model. That cannot match a paraphrase, so the score says little about Reef. On 60 other descriptions the neural model raised the hits from 7% to 85%.
* **Where.** `shoal/demo/`, `shoal/eval/hard3/`, `shoal/apps/web/lib/`, `shoal/README.md`.
* **Done when.** Both films are in the repository, one table shows the first run with words and the first run with the neural model side by side, each defect has a test, and Shoal is merged.
* **Against it.** The neural score may disappoint, as 5 of 11 suggests. Publish it anyway, and do not tune for it. The defects are Shoal's, not Reef's, and three small fixes are the limit.

### Task 7. Find the honest size limit

* **What.** One run with real text embeddings of 1,536 dimensions and binary storage, at 100,000, 300,000 and 1,000,000 documents. Measure disk, memory, loading, restart, common queries, and how many right answers approximate search finds.
* **Why.** "How much can I put in?" has no answer today. The branch was measured with at most 68,000 full documents in one namespace, and approximate search only with generated vectors. The default settings hide a trap: the vector cache holds about 86,000 vectors of 1,536 dimensions. A larger column is read from disk by every search.
* **One improvement is allowed.** If a vector search takes over 200 ms at the size you need, compare first in float32 and repeat only the close cases in float64. The answers stay the same. The roadmap rates it S (T13).
* **Where.** `reef/benchmarks/`, the README section on sizing. If needed, `reef/reef/vector_cache.py` and `reef/reef/ann.py`.
* **Done when.** The README names one number of documents for 384 and one for 1,536 dimensions, with memory, disk and speed. It also names the two settings to raise: `REEF_VECTOR_CACHE_BYTES` and `REEF_ANN_EXACT_BELOW`.
* **Against it.** Measuring invites the next round of optimising. That is why only one improvement is allowed. If you stay under 50,000 documents per namespace, write that number into the README and skip the task.

### When to stop

After task 5 Reef is finished. After task 6 Shoal is finished. After task 7 nothing is planned. From then on only three things justify work on Reef:

1. A wrong answer, lost data or a crash.
2. Something that your own application needs and cannot do.
3. A limit in the README that your own numbers show you are reaching.

### What must be true before Reef replaces the release

| Must be true | State today |
| --- | --- |
| No known wrong answer and no known way to lose data | True. About 95,000 generated requests and two reviews found none |
| Suite and 121 SDK comparisons pass on the merged commit | Passed on `f63121a`: 2,965 tests, 121 of 121. Not yet on the commit with the two fixes after it |
| Long checks pass on the final code | Partly. 228 kills passed on `f63121a`. The long comparison and the fuzz campaign were shortened; they found two defects, now fixed, and two fuzzers that were wrong themselves, since repaired (task 5) |
| Upgrade, restore and way back tried at real size | True for 2.8 GB: 0 of 40 answers different (task 4) |
| The image was built, started and stopped cleanly | True on the remote for `cc8aa0f`. Not tried with a real database |
| No common query became clearly slower | True. Only `sum_range_1` is confirmed slower than the baseline, by 2.6 ms ([report](reports/r10/final/latency.md)) |
| The newest SDKs were tried | True for Python 3.5.0 and TypeScript 2.16.0 (task 3) |
| One bad query cannot kill the server | The limit is on in `compose.yaml`: eight worst queries took 1.6 GB of 4. Not tried in a container |
| The README tells an operator what the upgrade changes | Partly. The wider rights of `write` keys are only in `reef/COMPATIBILITY.md` |
| The documents agree with each other | Not yet (task 2) |
| A second copy of the work exists | Not yet (task 1) |

### The other honest reading

If one namespace will hold more than 100,000 documents with vectors within a year, size is the main risk. Then task 7 comes before task 5, and the questions about approximate search open again. I picked the first reading: one team, up to about 100,000 documents with vectors per namespace. Nothing in the evidence points to more, and on size the branch should be no worse than the release that it replaces.

## 2. Keep, freeze, remove

Keep: part of the product. Freeze: stays as it is, only defects get fixed. Remove: in task 2. Speed figures come from "How fast is it" in `reef/README.md`, with 68,000 messages.

| Part | Verdict | Reason |
| --- | --- | --- |
| Filters, sorting, counts and groups from the indexes; BM25 with filters | Keep | The main gain. Nine of the ten query shapes that took 16 to 19 s now take 8 to 71 ms, and nobody found a wrong answer |
| Cancelling, order of admission, bulk reads | Keep | A search after five abandoned requests took 2.7 s, now 26 ms |
| Filter writes in two phases, queue for writes | Keep | Large filter writes held the write lock for 10 to 15 s, now 1.3 to 5.3 s |
| Background worker, index builds in small steps | Keep | A changed text option took 40 s, now 4 ms. Other writes no longer fail during a rebuild |
| Vector cache, warm hint | Keep | Nearest 10 vectors: 378 ms, now 127 |
| Provider connection, cache of embeddings | Keep | Queries that wait for a provider no longer hold a query slot |
| Plan header, `explain_query` | Keep | Shows one person why a query is slow |
| `order_by`, `limit: 0`, status codes, roles, error texts | Keep | Compatibility is the goal: 253 of 264 rows are verified |
| Plain backup; export and import | Keep | The documented way back, and the only way to move one namespace to another instance |
| Suite, SDK comparisons, locked responses, old-against-new comparison, oracle, kill test | Keep | The SDK comparisons and the oracle found real defects |
| Binary vector format and its converter | Freeze, off | See below |
| Incremental backup | Freeze | It works and Shoal uses it. The plain backup stays the default |
| Recall sampling, as metric and warning | Freeze | Otherwise nobody notices when approximate search gets worse |
| The 26 path switches | Freeze | The tests need them. After task 2 they also help in an emergency |
| `strict-filters`, `max-distance` | Freeze | Shoal uses both |
| `REEF_FILTER_WRITES=locked`, `REEF_REFERENCE_STATUS`, `REEF_HELP_URL` | Freeze | Small and off by default. The first is your decision of 23 December |
| `/v1` routes, old `i8` mode | Freeze | Already in the release. The SDK comparisons need the mode |
| Pinned namespaces and their workers | Freeze | Already in the release. An indexed namespace no longer keeps its rows in memory, so a pin brings little |
| Encryption per namespace | Freeze | Already in the release. Such a namespace is never indexed, so it suits small ones only. For the rest, encrypt the disk |
| Local shards | Freeze | Already in the release. No gain on one disk |
| Lean proofs and traces | Freeze | They found no defect in Reef. Run them before a release only. Delete them the first time they block a change |
| Fuzzers, simulation, harness modes | Freeze | Short runs are in the suite, long ones belong before a release. No new ones |
| Memory limit per query | Freeze, on | `compose.yaml` sets it to 32 MiB (task 4) |
| Shadow comparison | Remove | It has never found a difference, and the test harness does the same work. To check a doubtful answer, start a second Reef with `REEF_INDEX=0` on a restored backup and compare |
| Automatic adjustment and trials | Remove | It changes answers by itself, reacts after weeks and has two open findings. This reverses recommendation 4 of the roadmap |
| `date-units` | Remove | Nobody uses it, and the types of the official SDK do not allow it |
| `REEF_WRITE_BATCH`, `tokenize_positions` | Remove | The first is only for comparisons, and the README already announces its end. The second has no caller |
| Old plans and reviews as lists of work | Remove | Too many documents list open work. `reef/docs/history/REVIEW-2.md` still calls 30 findings open. By their titles the plan solved those that mattered, and the rest is style or minor. I checked two in the code, and both are fixed |

### Binary vector format

**Since round U4 of the [use-case plan](PLAN-USE-CASES.md) it is the default for new databases**, although the second of the four conditions below is still open and the fourth was met in another way. Existing databases keep their format. Two formats for ever is the worst result, because everything must then be tested twice.

* **Gain.** A database of 50,000 vectors with 384 dimensions shrank from 795 to 230 MB (one agent measurement, not repeated). With 1,536 dimensions I expect about 40 GB per million documents as text, against 8 to 10 GB.
* **It becomes the default when all four are true.** (1) The 11 failing tests ([list](reports/r10/final/kills-upgrade-format2.md#3-the-suite-with-reef_body_format2)) are adapted, and suite and SDK comparisons pass with `REEF_BODY_FORMAT=2`. (2) A release that reads the format has shipped, so there is a way back. (3) Converting and restoring a database of several GB was tried. (4) Task 7 used it without a problem.
* **State on 28 December.** (1) Met: the 11 tests are adapted, and at the gate of U4 the whole suite passed in both formats and the SDK comparison with format 2. (2) **Not met:** no release is tagged, and the commit that reads the format (`e6b11c4`) was only on the branch of this round, not yet on `master`. So the owner either ships a release first or accepts that there is no released way back. (3) Met: 60,000 documents of 1,536 dimensions took 2,355 MB in format 1. Converted to format 2 in 172 s they took 593 MB, and converted back in 54 s 2,471 MB. A restored backup of each format, the converted file and the file after the way back gave the same rows for 90 queries, and the index check found nothing. (4) In place of task 7, eight of the thirteen replays measured it, one with 193,000 documents. Task 7 itself was not done.
* **The danger is going back.** Release `08db7a8` opens such a file, answers most queries with errors and still accepts writes.

### Reader processes

Not now. Real use can reopen the question.

* **Concurrency is not your limit.** One hundred people who each search once a minute make fewer than two searches a second. Shoal got 5.7 whole searches a second out of Reef with 200,000 messages, each made of 3 to 9 requests, while two more people were posting (one run, busy machine). Counted in single requests, Reef answers about 40 word searches, 15 sentence searches or 10 vector searches a second with 68,000 messages (measured once, shared machine). So the vector search is the first limit, and task 7 looks at it.
* **The price.** The report (`reef/docs/reports/r10/round-4/reader-processes.md`) estimates 8 to 12 working days. The prototype gave about 2.5 times the throughput. It ends the rule "one process".
* **Cheaper steps, in this order.** Allow more than the 2 processors in `reef/compose.yaml`, because counts by group used up to 3.4. Run one Reef per application. Ask for pages instead of lists of 10,000 ids. Set `REEF_MAX_CONCURRENT_QUERIES=4` if most queries are short lists. Then the float32 pass of task 7.
* **Not worth trying.** Merging equal requests, because nobody has shown that they arrive together. Fewer handovers of Python's lock between SQLite and Python, because P16 already cut the worst case from 1.36 million per 40 requests to at most 76,000.
* **Reopen when** `reef_queries_rejected_total` keeps rising, or your application needs more than those numbers for hours, or the access log shows short queries waiting behind long ones.

### Which checks run when

| When | What |
| --- | --- |
| Every change | `ruff` and the whole suite (about 14 minutes). It contains short runs of the harness, the oracle and the fuzzers. If requests or responses change, also the 121 SDK comparisons |
| Once before a release, on the exact commit | Lean, locked responses, TypeScript check. Old-against-new comparison with 20,000 requests and three seeds. All harness modes with 300 requests. Fuzz campaign, 100 kills, upgrade and way back. The suite with `REEF_BODY_FORMAT=2`. Speed against the last release on an idle machine. Image build and start |
| Not again | New harnesses, proofs and modes. A defect gets one test in the suite |

The tests are now larger than the code and overlap. They are paid for and run by themselves, so leave them. If you want less, delete the Lean files first: they check a model of the code, not the code.

## 3. Not worth doing

| Group | Items | Why not | What would reopen it |
| --- | --- | --- | --- |
| Refactoring | M1 to M5, M7, M8: bare thresholds, a class of 777 lines, a function of 536 lines, private imports, repeated logic, tests on private state | No user notices, and each needs the full check again. M6 is done, M10 goes with task 2, and M9 (stale comments) can wait until a file is open anyway | A defect that is hard to fix because of the structure. Then change that file only. M5 first, if `explain_query` and an answer ever disagree |
| Round 6 | P61 to P68 | Each waits for a need, and nobody has shown one. You accept one limit: while a large bulk edit runs, other writes wait 1 to 5 s | Your application cannot accept that wait (P62), needs boosted rankings under 200 ms (P63), or has sentence searches over 200 ms (P67) |
| Rounds 7 to 12 | P75 to P94, a second index engine beside the first | The roadmap's own rule is to stop if SQLite meets the targets. P75 shrinks to task 7, P76 to one default in task 4 | Task 7 shows that the float32 pass is not enough for the size you need |
| Missing features of turbopuffer | Word positions, queries over several namespaces, admin page, key reload without restart, audit log, copies across regions, key services, 409 while an index builds, more tokenizers | Of the ranked top 15 in `reef/docs/FEATURE-GAPS.md`, 1 to 11 are built and 12 is the memory limit of task 4. That leaves 13 to 15. Phrase search takes 42 ms without positions. Queries over several namespaces would be a new route outside the API. For keys a restart is enough. The rest is for fleets | Your application needs one. Tokenizers only for Chinese, Japanese or Korean texts |
| Small open findings | B5-2 (a stop during a backfill can wait its whole time limit), A-5 (null vectors in old data have only a unit test), TEST-1 (two edited tests, in `test_r8_validation.py` and `test_recall_memory.py`, cover less than before), the v1 schema route (shows the schema to a key with `write` but no `read`), one quota for 256 pins | Documented, a gap in a test, or impossible through the API. B5-1 is fixed | It happens to you |
| Missed speed targets | Fuzzy filter 1.2 s, time decay 1.6 s, grouping by a list 1.6 s, and the rest of the README's table | Rare queries, and the README is honest about them | Your application uses one of them often |
| More proof | New proofs, fuzzers, oracles, another review of everything | The last 95,000 requests found nothing. New tools bring findings about themselves | A wrong answer in real use |
| Shoal | More scenario sets, stricter judges, more films, scores for the old sets, user management | It is a demonstration. New sets mostly measure Shoal's agent, not Reef | Real people use Shoal |

## 4. Decisions for the owner

1. **May the two branches be pushed now, without a merge?** Recommended: yes.
   Yes: a second copy exists, and the automatic checks start. No: one broken disk loses the work, and the image stays untested.
2. **Are Rounds 6 to 12 struck, and is Reef closed for new features?** Recommended: yes.
   Yes: the list of findings ends, because nothing new is added. No: pick one package after task 7, and expect new findings with it.
3. **Should the reader processes be built?** Recommended: no.
   No: a second application gets its own Reef. Yes: 8 to 12 working days by the report's estimate, and Reef is no longer one process.
4. **Will one namespace hold more than 100,000 documents with vectors within a year?** I assume no.
   No: the order above stays. Yes: task 7 moves before task 5, and the float32 pass becomes likely.
5. **Merge after tasks 1 to 5, with vectors stored as text by default and binary storage decided one release later?** Recommended: yes.
   Yes: the old release can still read the file, so there are two ways back. Task 4 proves that at real size. No, binary at once: files are about 3.5 times smaller now, but going back needs a conversion first or the backup.

## 5. What I could not verify

* **The remote.** The 44 commits come from this repository's own record, last updated on 22 December. I did not contact the remote and do not know who can read it.
* **Speed against the release.** The comparison on an idle machine was still running. All "after" figures were taken by each package's engineer on a shared machine, by another method than the "before" figures.
* **Measured once.** The file sizes of the binary format, the throughput with several clients, and the effect of more samples. Nobody repeated them.
* **My arithmetic.** 40 GB per million documents, 86,000 vectors in the cache, and 20 days until the first adjustment. The last assumes 1,000 approximate searches a day.
* **The float32 pass.** I expect it to be several times faster. Nobody has measured it.
* **Taken from the lead engineer.** The 95,000 generated requests. For the 2,954 tests I saw the ends of both logs (1,405 and 1,549 passed).
* **The newest SDK versions.** I did not look them up. I only know that 3.5.0 and 2.16.0 exist.
* **Docker.** Nobody knows whether the image starts. The jobs on the remote are the first real test.
* **The films.** I read their logs and did not watch them. A second take of the walkthrough was running. That the rule on private texts explains two misses is my reading.
* **Real embeddings.** I did not check whether a public set with 1,536 dimensions can be downloaded here.
* **Your use of the release.** If no real data is in it yet, the way back matters less, and task 4 gets shorter.

**Results that would change this list**

* A night in task 4 in which memory or disk keep growing: fix that before the merge.
* A common query that really is 20% and 50 ms slower on an idle machine: the same.
* Few right answers from approximate search on real embeddings in task 7: raise the limit up to which search is exact, before anyone tunes the approximation.
* Your own logs with more than a few searches a second for hours: look at the reader processes again.
