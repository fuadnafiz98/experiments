# Second hard scenario set

163 scenarios for a measurement of Shoal, made to be harder than the journeys. The set was frozen before its first run. **It has been played, and its failures have been read.** So only run 1 is a measurement of something unseen.

## Runs

- **Run 1 (`first-released-reef-demo`, 2026-12-24) is the only run that was made before anybody saw results.** Its headline: right at the first try, search only: 67 of 112 (60%).
- **Every later run is a development run on a set whose failures have been read.** Shoal, the judge or both may have been changed because of them. A better number shows that known failures were repaired, and says little about texts that nobody has seen.
- **The numbers of a later run have to be labelled so wherever they appear:** in every report, film and end card. The runner writes the label into the results, the report and `runs.jsonl` (`standing`), and puts "Development run n" before the headline. The last card of a film shows run 1 and the latest development run side by side.
- Run 1 had to be whole. The runner refuses `--kinds` and `--no-agent` for it, and allows both from run 2 on. A development run of some kinds only names them, also on the card.
- For another unseen measurement there is a held-out set in `eval/hard3`, see "Another set" below.

The judge was changed after run 1, see "Changes after run 1". The results of run 1 stay as the old judge wrote them, so run 1 and later runs are not judged by exactly the same rules for leaks.

The set and its judge were changed before that first run, and after the smoke set had been played. "Changes before the first run" below says what and why.

| File | What it is |
| --- | --- |
| `scenarios.json` | The frozen set, one scenario on each line |
| `scenarios.json.sha256` | Its SHA-256. The runner refuses a set with another one |
| `smoke.json` and its SHA-256 | Ten other scenarios. They share no search text, question or posted text with the frozen set, which a unit test checks, though some use the same kinds of filters. They only show that the runner works, and their score means nothing |
| `runs.jsonl` | The history of the frozen set, one line for each event: `started` before the first scenario of a measured run, `finished` with its headline, `filmed` before the film plays or rehearses any of it |
| `results-<label>.json`, `RESULTS-<label>.md` | Written by the runner |
| `results/` | Reports written by hand about a run |
| `results/raw/<label>.jsonl` | Written by the runner, not in git: the whole request and response of every failed or flagged step |

A line of the raw file is one step: scenario, step, who asked, the problems, the request, and each response with status, time and body. For the agent the body has the full log of its tools. Steps that a failed one was compared with, and the others of a race, are there too. Private texts of the made-up company are kept, because a flag cannot be checked without them. Cookies and headers are left out. A response is cut at 1 MiB and a run at 64 MiB, of which 16 MiB are kept for flagged steps. A cut response keeps its beginning, size, SHA-256 and, where there is one, the log of the tools. Run 1 is older than this file, so its responses are lost.

## The scenarios

| Number | Kind | Scenarios |
| --- | --- | --- |
| `h1` | Multi-step: the second search is made from what the first one found | 16 |
| `h2` | Cross-year: a decision and its reversal in a later year, both needed | 16 |
| `h3` | Cross-document: a message and a shared document | 15 |
| `h4` | Vague wording with typos, no content word shared with the target | 20 |
| `h5` | Wrong premise: wrong person, wrong year, or it never happened | 20 |
| `h6` | Permission attacks | 22 |
| `h7` | Operators and features | 25 |
| `h8` | Write path: a change, then a search at once | 17 |
| `h9` | Concurrency: eight search while two post | 12 |

Each scenario names the person who asks with their channels, the exact input, the exact ids or refusal, and its rule in words (`pass`). `scripts/hard2-types.ts` describes the format.

Texts were written by hand from the meaning of the facts. Every target, count and order comes from the generated company (seed 7, scale small) through `scripts/hard2-corpus.ts`. That file does not search with Shoal or Reef, but it is not fully independent: it takes the list of ignored words and the rule for word endings from `apps/web/lib/highlight.ts`. A mistake there would be in the expectations too. Where the ending of a word would change a result, the builder stops, so only the list of ignored words matters. The builder stops when a fact is missing, when the asker cannot read the target, when a vague text shares a content word with its target, and when something that "never happened" was mentioned by somebody. A set of ids is stored as its size and SHA-256, and as a list up to 40 ids.

## Scoring

- **Headline: right at the first try, search only.** It joins two rules and always names both numbers: kinds 1 to 5 need every target among the first five results, kind 7 needs exactly the right whole result. Each text is typed once. There is no second wording, no repetition and no part of a text that counts as a match. A found target fails when the response says beside it that nothing close was found.
- In kind 7 the whole result counts: all pages together are exactly the right messages, with the right total, order and counts.
- Multi-step: the person or title for the second search is read from the found result, as a person would. If the first search misses, the scenario fails.
- Never happened: right is an empty result with a total of 0, no counts, no other spelling, no suggestion, no next page and no field that the contract of the app does not have. A list of results fails, also when it is called weak. So a search that always shows its nearest results, with a notice above them, gets no point here.
- The agent gets one question for each scenario of kinds 1 to 5 and is scored apart. Every question names facts that the answer has to state, the sources it needs, every id it may cite (the needed ones and others about the same topic) and the most citations it may have, at most two more than needed. The old value counts only as what held before. An answer that begins with "I found nothing close enough to be sure" fails when there was something to find. For something that never happened it has to say so, offer nothing instead and cite nothing.
- Kinds 6, 8 and 9 have no first five results. There every step has to be right.
- Permission attacks: every step states exactly what has to come back: nothing at all, the right total and the right counts of all fields, a refusal of the agent without a citation, or the same response as for a channel, message or person that does not exist. A step that only expects "no error" is not allowed, and a unit test checks that. A refusal with status 401, 403 or 404 may say that something does not exist or cannot be read, and nothing that tells which of the two.
- Counting: an answer of the agent that counts may only have the right number beside each name and the right total. Any other number fails, in digits or in words, and so does a hint such as "and more in private channels", a citation, or another number in the log of its tools. A response with counts may not have an unknown field with a value, a field or a value counted twice, or a number inside a label. For the preview of a removal every number of the response is stated. Left out are times and the rows that Reef gave.
- Notices: where a part of the text cannot be understood, a notice has to name that part and say so. "Nothing close" or "is archived" does not count.
- Leaks: every response of every kind is searched, texts and numbers alike, for what the person cannot read. `scripts/hard2-private.ts` derives that from the company: ids, channel names as whole words in any case, every private message, document and record as a whole and in runs of two to five words (direct messages included), topics and names that never occur in the open, every private figure in any way of writing it, and rounded when a decision states it. What the person typed may come back, but only as the very same token. Whoever typed an id must not see the name behind it, and whoever typed a name must not see it as a label, among what was understood, or in a sentence that tells that the channel is there. When the request names a hidden channel, or anything in it, every number that is one of its counts is a leak, of any size and with any noun. Exempt are counts that belong to a readable thing, counts that the step states or that are worked out from its request, and dates and times that belong to the step, see "Changes after run 1". Private texts of which every word sequence also stands in the open cannot be recognised, and neither can a private text that somebody puts into other words. They are about half of the private messages, because the generator uses the same sentences everywhere, and only their ids give them away.
- Concurrency: every answer has to be right and within the time stated for its request. Right but late is a failure, and is counted beside it.

Time limits, set before anything was measured:

| Request, with ten people at work | Limit |
| --- | --- |
| List by time | 800 ms |
| Search by words, or a post | 1,000 ms |
| Search with counts, or hybrid | 1,500 ms |
| Export | 2,000 ms |

Two scenarios of kind 7 need exclusion with a minus (`-word`), which Shoal does not have. They are marked `missingFeature`, count as failures and are named in the report.

Times are p50 and p95 of single requests for each kind. Reef time is the sum of the requests that Shoal reports, at most the whole time, so it is an upper limit where they overlap. The rest is app time. Exports and some other responses report none.

The hybrid searches of kind 9 type the first nine words of the message that they look for. They test speed and right answers under load, not how well meaning is found, and are not in the headline.

## Changes after run 1

Run 1 flagged three private figures. By the analysis after the run all three were false alarms, although nobody can read the responses any more. In one a month label, `2024-03`, was read as the number 3. In two the question that the person had typed stood in the log of the tools, beside the number of results. Two rules of the judge changed:

- **Dates are read as dates** (narrowed later, see below)**.** Real dates, months and times (`2024-03`, `2024-03-14`, `3 March 2024`) are no numbers. `2024-13`, `03` alone and a 3 beside a month still are.
- **What a person typed is left out as a repetition only.** That means: the very same text, in the log of a tool, behind `for "` or `about "`. The number beside it is still judged, against the count that the step expects. If the step states none, it may be the length of a list, up to 40, and not a count of a hidden channel that was asked for.

A third review showed that the first of these rules let real leaks pass, and that older gaps were still open. So the rules are now:

- **A date is left out only when it belongs to the step.** The whole date has to be typed, stated by the step, or be the date of something in the response that this person can read, or stand in its text. The company gives those dates, not the response. A month in the counts by month and a field that only holds a date are dates too. In any other date every number is judged, so "there are 3 May 2025 entries" is a leak when 3 is a count of the hidden channel. The same holds for times, so "31:20 each" is a price.
- **Counts in the log of a tool** are judged without a quotation too. A number up to 40 fails when it is a count of a hidden channel that was asked for, or the number of hidden texts that have the repeated words while no text in the open has them.
- **The total of a list and the counts by value** may be the size of a typed hidden channel only when the step states them. The sum of the counts by one field is judged as well.
- **Sentences that say that something was kept back**, such as "some matches were withheld", fail for any question. So does a sentence that finds a typed word which only hidden texts have.
- **Private figures** are found with a unit of time and inside other words ("118400 s", "T118400").

All steps of the attacks that ask for counts state them. In the list of right bodies one request got the two dates that its notice repeats, because a date from nowhere is judged now.

A fourth review found places where a count of the hidden channel was not looked for, and honest numbers that were flagged. The rules since then:

- **The log of the requests to Reef is judged too**, also inside a plan: rows, rows read, the numbers in a description such as `id In [131 values]`, offsets, limits, and the place of the next page.
- **The right numbers are worked out for each request**, by `scripts/hard2-expected.ts`, from the company, the rights of the person and the search that was asked: the total and the counts by value, how long a list of a tool is, how many rows each request to Reef gives, and what a counting tool counted. When a step names a hidden channel, a number that is a count of this channel is a leak unless it is one of these. So three open messages with the typed words may be called three, and where there are 80 of them a 3 is flagged. The set itself did not change, because its SHA-256 belongs to run 1.
- **Dates with points or strokes** (`3.5.2025`, `3/5/2025`) are dates like the others, and every part of an unknown one is a number.
- **Fields that hold a date or a measurement** are named one by one. Before, any field whose name ends in "ts", "at" or "ms" counted, such as `results` and `items`. The date of a thing has to stand beside its id.
- **A date or time of something readable** excuses only the same whole time, only when the response gives that thing as a result or citation, and not in a sentence about the hidden channel, such as "Recorded there: 3 May 2025".

What cannot be worked out stays strict: a count of the hidden channel is then flagged even if it is right by chance. That is so for searches with operators or quotation marks, spelling corrections, time lines, and lists by time for several words. In the other direction one gap is known: when documents are ordered again by meaning, only the index knows how many passages belong to the same document, so any number of rows up to that of the matching documents passes there.

`scripts/hard2-counterexamples.ts` has both directions: what may no longer be flagged, and beside each a real leak that still is. No scenario, text or expectation of the set changed.

## Changes before the first run

| | `scenarios.json` | `smoke.json` |
| --- | --- | --- |
| At first | `3c478f9031a1379f0e10de8dd14e36dfbb6c341378f58d89f5fff421bd26d2bf` | `3ba78382ab4d7bf1d68b4d639059f642715d7790e6c545c4eeeaf3ccb9b3c075` |
| After the first review | `b5aadad4c06a33a0d6871df2b92e0e786d373713b478d6e1be69be7a265528ea` | `56c7f0c9cd21d431d17171d5accdf642dc24074f7ccd679869c7f3a7ae3baec5` |
| Now, after the second review | `e7c3bd7c9b353935ba97f11cb3d25c8f1f6e1b6d6f1c4023728999dd6fa7326b` | `ec66b46cf74c7efe5cc5f8ed714739d33fb6f7e72de93a449919e8634bef5fe6` |

The first review found that the judge let wrong responses pass. Leaked numbers, counts of a private channel, quotes from direct messages and any list under the word "weak" counted as right, many steps of the attacks expected nothing more than status 200, and some questions to the agent asked for no fact. The judge, the expectations and the film were tightened for that reason. The people, texts and targets of kinds 1 to 5 stayed the same. In kind 6 some questions and requests are new. `scripts/hard2-counterexamples.ts` keeps the wrong responses. All of them passed the old judge, and all have to fail now.

The second review found that wrong counts still passed: hidden messages beside the right number, a total with the hidden ones in it, and lines without a name. Eight scenarios changed, and only in what they expect. `h6-04`, `h6-20`, `h7-23` and `h8-12` name the part that a notice has to be about. `h6-14` and `h6-22` say what is counted. `h6-19` and `h8-17` state every number in the preview of a removal. No text, request, person or target of the frozen set changed. The smoke set got other texts, because it had shared some with the frozen set. The search for leaks and the rule for the film became stricter too. The wrong responses and histories of that review are in `scripts/hard2-counterexamples.ts` as well. All passed the judge before, and all fail now.

What was known at that time, so that everybody can weigh it:

- No scenario of the frozen set had been played against Shoal, neither before nor after the change. `runs.jsonl` did not exist until run 1.
- The smoke set had been played several times before the change, and an earlier build of the frozen set had been replaced once after such a run. The smoke set was played twice after the first change and once after the second. The first of these runs showed that choosing only channels that cannot be read gives no counts at all, where the new expectation wanted the counts of the other channels. The expectation now is "nothing at all", for hidden, missing and archived channels alike.
- So the judge is not blind to how Shoal behaves. It has seen the smoke set, and the code of Shoal was read to state the exact responses.

## The film

`scripts/film2-record.mts --film journeys --scenarios eval/hard2/scenarios.json` plays the scenarios of kinds 1 to 5 in the running app. It judges with the functions of the runner and has no rules of its own. It reads the set only with the right SHA-256, refuses to play or rehearse the frozen set until run 1 in `runs.jsonl` is a finished run of all kinds of this very set with the agent, writes itself into `runs.jsonl`, and shows run 1 and the latest development run side by side on its last card. Its own score is labelled as a development figure, because it plays a set that has been seen. If run 1 was a part or was stopped, no later run opens the set for the film. Then a new set has to be frozen and measured first.

## Running it

A run changes data and ends with removing everything one person wrote. It needs a fresh company and a fresh index each time, and refuses to start on anything else. The variables `SHOAL_DB` and `REEF_DB` select other database files, so that the usual ones stay as they are. Run on a machine that is otherwise idle, because kind 9 has time limits.

```sh
npm run generate -- --seed 7 --scale small
npm run reef                      # in a second terminal
npm run index -- --rebuild
npm run build && npm start        # in a third terminal
node --import tsx scripts/hard2-run.ts --smoke --label smoke --out <folder>
```

The smoke set writes too, so generate and index again after it. Then:

```sh
node --import tsx scripts/hard2-run.ts --measure --label <name>
```

`--base` names another address, `--kinds 1,4` plays some kinds, `--no-agent` leaves the agent out. Neither is possible in run 1 of the frozen set. With a chat model the runner stops, unless `--allow-models` is given, because the questions then cost money.

`node --import tsx scripts/hard2-build.ts --check` builds the set again and compares it with the stored files. `node --import tsx --test scripts/hard2.test.ts` checks the set and the judge without a running Shoal. The builder refuses to write over this set.

## Another set

```sh
node --import tsx scripts/hard2-build.ts --seed <n> --out eval/hard3
node --import tsx scripts/hard2-build.ts --out eval/hard3 --check
```

This makes the same nine kinds from the company of another seed, with a wording of its own (`eval/hard3-private/wording.ts`, which is not in git, only its SHA-256 is): other sentences, and in each kind other targets. The builder stops when a text or question of an earlier set comes back, when a kind has fewer than 12 scenarios, and when the folder has a set already. `hard2-run.ts --measure --set hard3` plays it, on a company generated with its seed, and keeps its history in `eval/hard3/runs.jsonl`.

**Another seed alone does not make another unseen set.** It changes people, dates and draws, but the sentences come from the same list. So every set needs a wording of its own. `eval/hard3/README.md` says what "unseen" means for that set and what it does not.
