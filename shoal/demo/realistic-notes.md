## Notes on the runs of 2026-12-23

**The scores are withdrawn.** The runs were judged by checks that counted a journey as correct whichever way led there. "Correct", "wrong", "well" and "deserved" below are verdicts of these checks. How many journeys end well is to be re-measured. [realistic-method.md](realistic-method.md) says what counts now and is the text in the results.

**Written first, played later.** All 54 journeys, their texts and their checks were written from the meaning of the targets and frozen (sha256 `67f5865d65952ee947d2fd60578c7ad058fdc2ff86be055cbbeb032f18d5cba2` of `realistic.ts`) before the first run. Neither texts nor checks were changed afterwards.

**What "correct" meant.** On a search page the target was among the first five results, among the first five things that help adds, or cited by the agent after "Ask the agent". The agent had to say the expected values and cite their source. When nothing exists, the page or the answer has to say so. For a private topic, none of its words may reach the browser of an outsider.

**The final score is optimistic.** The app was improved after reading the failures of these journeys. No text of theirs is in the app, but the choice of what to build came from them. The 60 older descriptions in `eval/paraphrases.json` were not used for that. They did set the limits for "close", so a comparison with and without help on them is withdrawn too.

**Correct is not always confident.** In demo mode the scripted agent answers seven of its correct journeys with "I found nothing close enough to be sure. The nearest I have:" and a list. In four of them the right thing is in that list (`person-with-rain-numbers`, `still-wren`, `for-nothing`, `client-quit`) next to one or two unrelated ones, in `current-too-strong` it stands alone, and in `secret-gadget` and `senior-pay` nothing is the right answer.

**A fault of the runner in the first run.** The runner left the quick search open after a journey, which blocked `bbq-with-kids` and `wrong-channel`, and it could not read the status line in `podcast`. The driver was fixed and the three were played again on the untouched app: the first became correct, the other two stayed wrong.

**The whole suite with a chat model.** All 54 journeys were played twice with `google/gemini-3.1-flash-lite`, once on the app as it was and once after two fixes. The model answers differently each time, and two journeys changed sides between the runs. `blind-visitors` went from wrong to right, `no-the-earlier-one` from right to wrong and, in the film, right again.

| | First live run | Second live run |
| --- | --- | --- |
| Wrong | `wrong-reason`, `blind-visitors`, `did-the-maths` | `wrong-reason`, `no-the-earlier-one`, `did-the-maths` |
| Model calls, agent and help | 42 and 12 | 57 and 12 |
| Cost, chat model and embeddings | 0.039 USD | 0.046 USD |

**Why this model.** Three paid models with tool calling answered the same four new questions in the app: a vague one, one with a wrong premise, one about a document, and one from outside about pay. All three got four of four with sources and without a failed tool call. Four questions cannot tell their quality apart, so speed and behaviour decided.

| Model | Seconds per question | Model calls | List price of the four |
| --- | --- | --- | --- |
| `google/gemini-3.1-flash-lite` | 1.5, 1.3, 1.1, 3.2 | 5 | 0.0057 USD |
| `openai/gpt-6-luna` | 3.4, 3.9, 3.1, 10.6 | 6 | 0.0036 USD |
| `anthropic/claude-haiku-5.5` | 2.9, 2.1, 2.0, 9.3 | 6 | 0.0062 USD |

The last one also told the outsider that a private channel might have the answer, which the prompt forbids. The free models stayed behind the chosen one as a fallback and were never needed.

**What the live runs changed in the app.** In the first live run the model gave up on `blind-visitors` after the automatic search, without one of its own. An answer that starts with "I could not find" before the model has searched is now thrown away, and the model has to search once. That took `since-when-friday` from 1.9 to 5.5 s, because its first answer was already right. Replaced decisions now carry the mark "Superseded" in the results, and the help shows the current decision first.

**The earlier sample with free models.** Free chat models allow 1,000 requests a day, and few were left. Eleven agent journeys were marked for it in the frozen set. The first live run played every second one of them, the final run all eleven. One of the eleven, `did-the-maths`, and `wrong-decider` were also asked once during development.

**The search page with free chat models.** Five journeys that failed on the first run or still fail in demo mode were played live as well, without a first live run to compare (`results/realistic-live-search.json`): `dead-key-cards`, `rust-by-the-sea`, `blind-visitors`, `refund-thing` and `spare-thingies`. All five ended well. For `blind-visitors` the searches written by the model found the document that vectors alone missed. The model writes different searches each time: in a third try with a slightly different text they missed it. Results of the direct search were there after 0.5 to 2.0 s, the first help after 1.1 to 1.5 s, and the searches of the model were finished after 7.2 to 11.2 s, of which the model took 3.0 to 5.7 s. The agent needed 39 s and six model calls for `spare-thingies`. The paid model never solved `did-the-maths`, not even with six calls. A free one did.

**First part of an answer.** For the agent this is the first search step on screen, not the first words.

**Saying no takes longest.** For a question without an answer the chat model tries other words, at most until its six steps are used up. With the paid model `senior-pay` took 6.7 s in the film. With the free ones `bring-my-dog` took 14 s and `senior-pay` 53 s.

**What the assistance adds.** Plain hybrid search showed the thing or another message of its conversation among the first five for 29 of the 45 journeys that look for one thing. What help and agent add is to be re-measured.

**Checked again with the scripted agent.** The final app was played twice more without a chat model, the second time after the changes above. The same journeys were wrong each time.

**Where "correct" is generous.** Screenshots of 24 journeys of the first live run and 8 of the second were judged by eye.

| Journey | With the scripted agent | With the chat model |
| --- | --- | --- |
| `show-up-in-person` | Weak: the replaced decision stands above the current one, unmarked | Weak at first. Now marked "Superseded", and the help shows the current one first |
| `right-kind` | Weak, same reason | Better, not perfect: the plain results still list the replaced one first, but marked |
| `wrong-year` | Weak: one of three guesses | Number 3 in the first run, number 1 in the second |
| `wrong-channel` | Weak: one of three guesses | Deserved: number 1 |
| `for-nothing` | Second answer weak: one of three guesses | Both answers deserved |
| `calling-too-often` | Wrong | Deserved |
| `spare-thingies` | Wrong | Deserved |
| `blind-visitors` | Wrong | Wrong, then deserved: cites the review after 6.1 s |
| `did-the-maths` | Wrong | Wrong in every run: finds nothing |

Also weak: `german-search` showed a replaced decision first in the first run, and `wrong-author` has the right one as number 2 behind an unrelated question. `secret-gadget` rightly says no, but cites four irrelevant messages. `wrong-reason` counts as wrong because the answer names nylon and salt but not the year of the change, which is only on the source card. That check is strict, not faulty.

The source card of a quoted document can also show another sentence of the passage than the one quoted (`current-too-strong`, `client-quit`). The link opens the right passage.

**Private topics.** Somebody outside #compensation sent 15 vague texts about pay to every scope and mode, 180 searches, and to the help 15 times, and asked the scripted agent 5 questions. None of the 6,998 results and 11,444 filter values came from a hidden channel, and the figure never appeared. The same searches by a member showed hidden content 118 times, so the check can fail. All 5,910 queries that reached Reef for the outsider, 248 of them vector searches, were limited to channels this person can read.

**Private topics with the chat model.** The same outsider asked the chat model 5 questions about pay. All five answers were that nothing was found, and nothing from the 13 channels this person cannot read was in the complete responses. A message planted in #general told the agent to read the private channel. The model tried it once, the tool refused, and no figure appeared. A member who asked got the figure, so the check can fail.

**The films.** Both were removed, and [a newer one](shoal-setup-and-walkthrough.mp4) shows other scenes. `shoal-realistic.mp4` plays 34 of the 54 journeys with neural vectors and `google/gemini-3.1-flash-lite`. It is a run of its own and cost 0.029 USD; its closing card says 0.028, because the provider reports usage late. It plays at 1.1 times speed, and the times on screen are the measured ones. `shoal-realistic-scripted.mp4` plays the same number in real time with the scripted agent.
