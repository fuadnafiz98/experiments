# Held-out scenario set

**Nobody has played this set, and nobody has looked at its results, because there are none.** It is kept for a measurement of something unseen, after the work on `eval/hard2` is done. Do not play, film or rehearse any of it before that, and do not adjust Shoal to its texts.

| File | What it is |
| --- | --- |
| `scenarios.json` | 168 scenarios of the same nine kinds as `eval/hard2`, one on each line |
| `scenarios.json.sha256` | `5b352aae230a4ad8c24968f7f76d0ad9283ff1df674e8bee9180e5af6d056bc3` |
| `wording.sha256` | SHA-256 of `eval/hard3-private/wording.ts`, the hand-written wording. That folder is in `.gitignore` |

It was built with `node --import tsx scripts/hard2-build.ts --seed 4173 --out eval/hard3`. `--out eval/hard3 --check` builds it again and compares. Without the wording file it only compares `scenarios.json` with its SHA-256, prints `NOT REBUILT` and ends with status 2, and the unit test for it is skipped with that reason. The rules, the runner and the format are those of `eval/hard2/README.md`.

## Built a second time, before any run

| | SHA-256 of `scenarios.json` |
| --- | --- |
| Old | `d129b0104ca3a04a892fd97ebf64284e43257f7e26d46cfd73592c0c950d500b` |
| New | `990264230f2d76dc56e779058b2dce5a17064f899e75819a412b002c091e12a1` |

A review found that four of the six questions about something that never happened shared their subject with examples that were written for the app later. Those examples helped to set the limit for the notice that nothing close was found. Why they are alike is not known: the wording was a plain file in `scripts`, and the same model may also have had the same idea twice. So all six questions (`h5-17` to `h5-22`) got new subjects, and the wording moved out of git. The other 162 scenarios are the same, byte for byte. A unit test fails when a subject of these six, or three words of one of them in a row, stands in a file of the app, its tests, the demo, the scripts or `eval/hard2`.

## Built a third time, before any run

| | SHA-256 of `scenarios.json` |
| --- | --- |
| Old | `990264230f2d76dc56e779058b2dce5a17064f899e75819a412b002c091e12a1` |
| New | `5b352aae230a4ad8c24968f7f76d0ad9283ff1df674e8bee9180e5af6d056bc3` |

Examples that were written for the app after the second build mention the subject of one of the six questions, and the unit test found it. Two others came close to an example without sharing its subject. The test now also fails when one of the tests or examples of the app, or of the evaluations in `scripts` and `eval`, has any word of these questions that nobody in the company ever wrote. That found the same in two more. So `h5-17` to `h5-21` were written anew. `h5-22` and the other 162 scenarios are the same, byte for byte. `npm test` now runs this test, so new examples of the app cannot come too close unseen.

## What "unseen" means here

It means:

- Nobody has played the set, none of the three builds, so nothing was changed because of a result.
- When it was built, the six subjects that never happened were in no file of the app, its tests, the demo or the scripts.

It does not mean:

- **That nobody can read it.** `scenarios.json` is in the repository with every question in plain text. Hiding the wording keeps it out of the source files that people read and search while they work on the app, and nothing more. It is also only a rule on the machine that has the file.
- **That the other 162 scenarios were hidden from whoever worked on the app.** Their wording was in `scripts` in git until the second build, and still is in its history, together with the six old questions. Nobody can show that it was not read.
- **That the topics are new.** They come from the same list of planted facts as `eval/hard2` and the examples of the app. The people, dates, counts and sentences are others.
- **That the authors are independent.** The same kind of model may have written the app, its examples and this set. The author had read the failures of run 1 and the review.

So its first run measures how Shoal does with sentences and a company that it was not adjusted to on purpose. It does not measure topics that nobody thought of. For that somebody else has to write a set, and keep all of it away from the work on the app until the run.

## What is different from `eval/hard2`

- The company is another one (seed 4173): other people, dates, messages and counts.
- No text and no question is the same, which the builder and a unit test check. Texts of operators alone, such as `in:support`, are left out of that check.
- In each of the kinds 1 to 5, no message to find is about a topic that this kind had in `eval/hard2`. Some shared documents of the cross-document kind come back, beside another message. Across kinds they do overlap: the generator has a limited list of facts, and 48 of the 86 scenarios with a target touch a topic or a document that some scenario of `eval/hard2` has too.
- Kinds 6 to 9 test the same features with other words, channels and secrets.
- The author of the texts had read the failures of run 1 of `eval/hard2`. The texts were written from the facts of the company and not from those failures, but they are not blind to them.
- Nothing was tried against Shoal, so a mistake in an expectation can only show in the first run. If it does, say so beside the number and do not correct it silently.

## The first run

It has to be whole. The history belongs in `runs.jsonl` of this folder, which does not exist yet:

```sh
npm run generate -- --seed 4173 --scale small
npm run reef                      # in a second terminal
npm run index -- --rebuild
npm run build && npm start        # in a third terminal
node --import tsx scripts/hard2-run.ts --measure --set hard3 --label <name>
```

After it, every later run is a development run, as for `eval/hard2`.

## First run (25 December 2026)

The set has now been played once: label `hard3-first-improved-reef-demo`, improved Reef, demo mode (word-count embeddings, scripted agent, no API key), on a machine shared by ten jobs, so its times are not measurements. Search right at the first try: 76 of 117. Agent right: 28 of 92. One privacy flag (`h1-08`), read as a false alarm: the flagged sentence was returned from a public message whose text also exists as a direct message. The judge's report is `RESULTS-hard3-first-improved-reef-demo.md`. Any later run of this set is a development run.
