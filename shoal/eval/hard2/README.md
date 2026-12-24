# Second hard scenario set

163 scenarios for the next measurement of Shoal, made to be harder than the journeys. **The set is frozen before its first run.** Nobody has played it, and Shoal was not adjusted to it. Run 1 is the measurement. The runner refuses to play it in part: `--kinds` and `--no-agent` work from run 2 on. Later runs show progress, but on something that has been seen.

The set and its judge were changed before that first run, and after the smoke set had been played. "Changes before the first run" below says what and why.

| File | What it is |
| --- | --- |
| `scenarios.json` | The frozen set, one scenario on each line |
| `scenarios.json.sha256` | Its SHA-256. The runner refuses a set with another one |
| `smoke.json` and its SHA-256 | Ten other scenarios. They share no search text, question or posted text with the frozen set, which a unit test checks, though some use the same kinds of filters. They only show that the runner works, and their score means nothing |
| `runs.jsonl` | The history of the frozen set, one line for each event: `started` before the first scenario of a measured run, `finished` with its headline, `filmed` before the film plays or rehearses any of it |
| `results-<label>.json`, `RESULTS-<label>.md` | Written by the runner |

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
- Leaks: every response of every kind is searched, texts and numbers alike, for what the person cannot read. `scripts/hard2-private.ts` derives that from the company: ids, channel names as whole words in any case, every private message, document and record as a whole and in runs of two to five words (direct messages included), topics and names that never occur in the open, every private figure in any way of writing it, and rounded when a decision states it. What the person typed may come back, but only as the very same token. Whoever typed an id must not see the name behind it, and whoever typed a name must not see it as a label, among what was understood, or in a sentence that tells that the channel is there. When the request names a hidden channel, or anything in it, every number that is one of its counts is a leak, of any size and with any noun. Exempt are counts that belong to a readable thing or to a list of results, times, and in the log of the agent the length of a list up to 40. Private texts of which every word sequence also stands in the open cannot be recognised, and neither can a private text that somebody puts into other words. They are about half of the private messages, because the generator uses the same sentences everywhere, and only their ids give them away.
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

## Changes before the first run

| | `scenarios.json` | `smoke.json` |
| --- | --- | --- |
| At first | `3c478f9031a1379f0e10de8dd14e36dfbb6c341378f58d89f5fff421bd26d2bf` | `3ba78382ab4d7bf1d68b4d639059f642715d7790e6c545c4eeeaf3ccb9b3c075` |
| After the first review | `b5aadad4c06a33a0d6871df2b92e0e786d373713b478d6e1be69be7a265528ea` | `56c7f0c9cd21d431d17171d5accdf642dc24074f7ccd679869c7f3a7ae3baec5` |
| Now, after the second review | `e7c3bd7c9b353935ba97f11cb3d25c8f1f6e1b6d6f1c4023728999dd6fa7326b` | `ec66b46cf74c7efe5cc5f8ed714739d33fb6f7e72de93a449919e8634bef5fe6` |

The first review found that the judge let wrong responses pass. Leaked numbers, counts of a private channel, quotes from direct messages and any list under the word "weak" counted as right, many steps of the attacks expected nothing more than status 200, and some questions to the agent asked for no fact. The judge, the expectations and the film were tightened for that reason. The people, texts and targets of kinds 1 to 5 stayed the same. In kind 6 some questions and requests are new. `scripts/hard2-counterexamples.ts` keeps the wrong responses. All of them passed the old judge, and all have to fail now.

The second review found that wrong counts still passed: hidden messages beside the right number, a total with the hidden ones in it, and lines without a name. Eight scenarios changed, and only in what they expect. `h6-04`, `h6-20`, `h7-23` and `h8-12` name the part that a notice has to be about. `h6-14` and `h6-22` say what is counted. `h6-19` and `h8-17` state every number in the preview of a removal. No text, request, person or target of the frozen set changed. The smoke set got other texts, because it had shared some with the frozen set. The search for leaks and the rule for the film became stricter too. The wrong responses and histories of that review are in `scripts/hard2-counterexamples.ts` as well. All passed the judge before, and all fail now.

What was known at that time, so that everybody can weigh it:

- No scenario of the frozen set has been played against Shoal, neither before nor after the change. `runs.jsonl` does not exist until the first measured run.
- The smoke set had been played several times before the change, and an earlier build of the frozen set had been replaced once after such a run. The smoke set was played twice after the first change and once after the second. The first of these runs showed that choosing only channels that cannot be read gives no counts at all, where the new expectation wanted the counts of the other channels. The expectation now is "nothing at all", for hidden, missing and archived channels alike.
- So the judge is not blind to how Shoal behaves. It has seen the smoke set, and the code of Shoal was read to state the exact responses.

## The film

`scripts/film2-record.mts --film journeys --scenarios eval/hard2/scenarios.json` plays the scenarios of kinds 1 to 5 in the running app. It judges with the functions of the runner and has no rules of its own. It reads the set only with the right SHA-256, refuses to play or rehearse the frozen set until run 1 in `runs.jsonl` is a finished run of all kinds of this very set with the agent, writes itself into `runs.jsonl`, and shows on its last card the headline of its own scenes and the one of the measurement with its run number. If run 1 was a part or was stopped, no later run opens the set for the film. Then a new set has to be frozen and measured first.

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
node --import tsx scripts/hard2-run.ts --measure --label first
```

`--base` names another address, `--kinds 1,4` plays some kinds, `--no-agent` leaves the agent out. Neither is possible in run 1 of the frozen set. With a chat model the runner stops, unless `--allow-models` is given, because the questions then cost money.

`node --import tsx scripts/hard2-build.ts --check` builds the set again and compares it with the stored files. `node --import tsx --test scripts/hard2.test.ts` checks the set and the judge without a running Shoal. Do not build a changed set over this one after its first run. Make a third one.
