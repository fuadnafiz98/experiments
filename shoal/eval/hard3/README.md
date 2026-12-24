# Held-out scenario set

**Nobody has played this set, and nobody has looked at its results, because there are none.** It is kept for a measurement of something unseen, after the work on `eval/hard2` is done. Do not play, film or rehearse any of it before that, and do not adjust Shoal to its texts.

| File | What it is |
| --- | --- |
| `scenarios.json` | 168 scenarios of the same nine kinds as `eval/hard2`, one on each line |
| `scenarios.json.sha256` | `d129b0104ca3a04a892fd97ebf64284e43257f7e26d46cfd73592c0c950d500b` |

It was built once with `node --import tsx scripts/hard2-build.ts --seed 4173 --out eval/hard3`. `--out eval/hard3 --check` builds it again and compares. The rules, the runner and the format are those of `eval/hard2/README.md`.

What is different from `eval/hard2`, and what is not:

- The company is another one (seed 4173): other people, dates, messages and counts.
- No text and no question is the same, which the builder and a unit test check. Texts of operators alone, such as `in:support`, are left out of that check.
- In each of the kinds 1 to 5, no message to find is about a topic that this kind had in `eval/hard2`. Some shared documents of the cross-document kind come back, beside another message. Across kinds they do overlap: the generator has a limited list of facts, and 48 of the 86 scenarios with a target touch a topic or a document that some scenario of `eval/hard2` has too.
- Kinds 6 to 9 test the same features with other words, channels and secrets.
- The author of the texts had read the failures of run 1 of `eval/hard2`. The texts were written from the facts of the company and not from those failures, but they are not blind to them.
- Nothing was tried against Shoal, so a mistake in an expectation can only show in the first run. If it does, say so beside the number and do not correct it silently.

The first run has to be whole. Its history belongs in `runs.jsonl` of this folder, which does not exist yet:

```sh
npm run generate -- --seed 4173 --scale small
npm run reef                      # in a second terminal
npm run index -- --rebuild
npm run build && npm start        # in a third terminal
node --import tsx scripts/hard2-run.ts --measure --set hard3 --label <name>
```

After it, every later run is a development run, as for `eval/hard2`.
