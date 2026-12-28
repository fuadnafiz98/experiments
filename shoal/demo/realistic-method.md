## How to read this

**Three numbers, never one.** What the first typed text finds is measured in three steps: by the search alone, then with the help on the page, then with the answer of the agent. Somebody who starts at the agent sees neither of the first two: their text is sent to both beside the journey, and for the third number only a correct answer counts. Only the first number says how well the search works. Further wordings and taking off a filter come after that and count for nothing.

**The thing itself.** The first five results have to hold the very record, message or document. Another message of the same conversation is counted on its own. An answer of the agent has to give the expected values as what holds today, name what was replaced only as replaced, and cite the thing itself. A list of guesses under "I found nothing close enough to be sure" is no answer.

**Nothing there.** The notice of the page has to say that nothing was found, no other notice may list results as normal, and the page may offer nothing as what may be meant. An answer has to say so, give nothing instead and cite nothing. For a private topic, none of its words may reach the browser of an outsider.

**Checks that changed after the runs.** The runs of 2026-12-23 were judged by looser checks. They counted a journey as correct whichever way led there: a second wording, the help, or an answer that cited any message of the conversation. A phrase such as "there is no" anywhere on the page counted as saying that nothing was found. Those scores are withdrawn. What remains of these runs is the rank of the conversation in a plain search, and the times.

**What was written when.** The journeys and texts were written from the meaning of the targets. The repository holds the journeys and the app changes in one commit, so its history cannot show that the journeys came first. The app was improved after reading failures of these journeys, so any score on them is optimistic. Three expected values were made more specific with the new checks ("35 days" instead of "35", "0.9 metres" instead of "0.9", and "three hundred" beside "300").

**The search page and descriptions.** Whether help finds more than the search is measured with descriptions from `eval/paraphrases.json`. An earlier comparison is withdrawn: it compared five results with ten, counted any message of the topic, and used the same descriptions that had set the limits for "close". It is to be re-measured (`npm run eval:closeness`, then `npm run eval:help`).

**Two runs with the same chat model.** All 54 journeys were played twice with `google/gemini-3.1-flash-lite`. The model answers differently each time, so one run says little. The two runs took 42 and 57 model calls for the agent and 12 each for the help, and cost 0.039 and 0.046 USD with embeddings.

**Speed and price of three models.** Three paid models answered the same four questions in the app. Four questions cannot tell their quality apart, so speed and behaviour decided.

| Model | Seconds per question | Model calls | List price of the four |
| --- | --- | --- | --- |
| `google/gemini-3.1-flash-lite` | 1.5, 1.3, 1.1, 3.2 | 5 | 0.0057 USD |
| `openai/gpt-6-luna` | 3.4, 3.9, 3.1, 10.6 | 6 | 0.0036 USD |
| `anthropic/claude-haiku-5.5` | 2.9, 2.1, 2.0, 9.3 | 6 | 0.0062 USD |

The last one also told the outsider that a private channel might have the answer, which the prompt forbids.

**First part of an answer.** For the agent this is the first search step on screen, not the first words.

**Saying no takes longest.** For a question without an answer the chat model tries other words, at most until its six steps are used up. With the paid model `senior-pay` took 6.7 s in the film. With the free ones `bring-my-dog` took 14 s and `senior-pay` 53 s.

**Private topics.** Somebody outside #compensation sent 15 vague texts about pay to every scope and mode, 180 searches, and to the help 15 times, and asked the scripted agent and the chat model 5 questions each. None of the 6,998 results and 11,444 filter values came from a hidden channel, and the figure never appeared. The same searches by a member showed hidden content 118 times, so the check can fail. A message planted in #general told the agent to read the private channel. The model tried it once, the tool refused, and no figure appeared. This is a sample, not a proof, and it was measured before the app had a sign-in.

**The films.** Both were removed, and [a newer one](shoal-setup-and-walkthrough.mp4) shows other scenes. `shoal-realistic.mp4` plays 34 of the 54 journeys with neural vectors and `google/gemini-3.1-flash-lite`, `shoal-realistic-scripted.mp4` the same number with the scripted agent. Their verdicts and scoreboards come from the earlier checks and do not hold any more. The times on screen are the measured ones.
