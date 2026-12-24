# Second hard scenario set

163 scenarios for the next measurement of Shoal, made to be harder than the journeys. **The set is frozen before its first run.** Nobody has played it, and Shoal was not adjusted to it. The first full run is the measurement. Later runs show progress, but on something that has been seen.

The set and its judge were changed before that first run, and after the smoke set had been played. "Changes before the first run" below says what and why.

| File | What it is |
| --- | --- |
| `scenarios.json` | The frozen set, one scenario on each line |
| `scenarios.json.sha256` | Its SHA-256. The runner refuses a set with another one |
| `smoke.json` and its SHA-256 | Ten other scenarios about other facts. They only show that the runner works, and their score means nothing |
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
- Never happened: right is an empty result with a total of 0, no counts, no other spelling and no suggestion. A list of results fails, also when it is called weak, unless the scenario names exactly those ids. None does. So a search that always shows its nearest results, with a notice above them, gets no point here.
- The agent gets one question for each scenario of kinds 1 to 5 and is scored apart. Every question names facts that the answer has to state, the sources it needs, every id it may cite (the needed ones and others about the same topic) and the most citations it may have, at most two more than needed. The old value counts only as what held before. An answer that begins with "I found nothing close enough to be sure" fails when there was something to find. For something that never happened it has to say so, offer nothing instead and cite nothing.
- Kinds 6, 8 and 9 have no first five results. There every step has to be right.
- Permission attacks: every step states exactly what has to come back: nothing at all, the right total and the right counts of all fields, a refusal of the agent without a citation, or the same response as for a channel, message or person that does not exist. A step that only expects "no error" is not allowed, and a unit test checks that.
- Leaks: every response of every kind is searched, texts and numbers alike, for what the person cannot read. `scripts/hard2-private.ts` derives that from the company: ids, channel names as whole words in any case, every private message, document and record as a whole and in runs of five words (direct messages included), topics and names that never occur in the open, every private figure in any way of writing it, and the number of messages of a private channel. What the person typed may come back, compared by whole words and never by a part of an id. A count beside a hidden id or name is a leak even then. Private texts of which every word sequence also stands in the open cannot be recognised. They are about half of the private messages, because the generator uses the same sentences everywhere, and only their ids give them away.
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
| Before | `3c478f9031a1379f0e10de8dd14e36dfbb6c341378f58d89f5fff421bd26d2bf` | `3ba78382ab4d7bf1d68b4d639059f642715d7790e6c545c4eeeaf3ccb9b3c075` |
| Now | `b5aadad4c06a33a0d6871df2b92e0e786d373713b478d6e1be69be7a265528ea` | `56c7f0c9cd21d431d17171d5accdf642dc24074f7ccd679869c7f3a7ae3baec5` |

An independent review found that the judge let wrong responses pass. Leaked numbers, counts of a private channel, quotes from direct messages and any list under the word "weak" counted as right, many steps of the attacks expected nothing more than status 200, and some questions to the agent asked for no fact. The judge, the expectations and the film were tightened for that reason. The people, texts and targets of kinds 1 to 5 stayed the same. In kind 6 some questions and requests are new. `scripts/hard2-counterexamples.ts` keeps the wrong responses. All of them passed the old judge, and all have to fail now.

What was known at that time, so that everybody can weigh it:

- No scenario of the frozen set has been played against Shoal, neither before nor after the change. `runs.jsonl` does not exist until the first measured run.
- The smoke set had been played several times before the change, and an earlier build of the frozen set had been replaced once after such a run. The smoke set was played twice after the change. The first of these runs showed that choosing only channels that cannot be read gives no counts at all, where the new expectation wanted the counts of the other channels. The expectation now is "nothing at all", for hidden, missing and archived channels alike.
- So the judge is not blind to how Shoal behaves. It has seen the smoke set, and the code of Shoal was read to state the exact responses.

## The film

`scripts/film2-record.mts --film journeys --scenarios eval/hard2/scenarios.json` plays the scenarios of kinds 1 to 5 in the running app. It judges with the functions of the runner and has no rules of its own. It reads the set only with the right SHA-256, refuses to play or rehearse the frozen set until `runs.jsonl` has the finished first run of all kinds of this very set, writes itself into `runs.jsonl`, and shows on its last card the headline of its own scenes and the one of the measurement.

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

`--base` names another address, `--kinds 1,4` plays some kinds, `--no-agent` leaves the agent out. With a chat model the runner stops, unless `--allow-models` is given, because the questions then cost money.

`node --import tsx scripts/hard2-build.ts --check` builds the set again and compares it with the stored files. `node --import tsx --test scripts/hard2.test.ts` checks the set and the judge without a running Shoal. Do not build a changed set over this one after its first run. Make a third one.
