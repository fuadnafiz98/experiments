# Results of the realistic journeys

People who are unsure, misspell, ramble, remember the wrong person, year or channel, or look for something that does not exist. Played in a browser with 20,001 generated messages and embeddings from openai/text-embedding-3-small.
Written by `npm run demo -- --suite realistic` from the runs in `results/` and the text in `realistic-notes.md`.

The people type 60 texts with a target, 333 words in total without filler. 44 texts share no word stem with what they look for, 16 share one, none more. The suite refuses to run otherwise.

## How to read this

**Written first, played later.** All 54 journeys, their texts and their checks were written from the meaning of the targets and frozen (sha256 `67f5865d65952ee947d2fd60578c7ad058fdc2ff86be055cbbeb032f18d5cba2` of `realistic.ts`) before the first run. Neither texts nor checks were changed afterwards.

**What "correct" means.** On a search page the target is among the first five results, among the first five things that help adds, or cited by the agent after "Ask the agent". The agent has to say the expected values and cite their source. When nothing exists, the page or the answer has to say so. For a private topic, none of its words may reach the browser of an outsider.

**The final score is optimistic.** The app was improved after reading the failures of these journeys. No text of theirs is in the app, but the choice of what to build came from them. The 60 older descriptions in `eval/paraphrases.json` were not used for that. For them, the first five messages hold the target 49 times and messages or help 57 times. The scripted agent cites it 58 times (`npm run eval:help`).

**Correct is not always confident.** In demo mode the scripted agent answers seven of its correct journeys with "I found nothing close enough to be sure. The nearest I have:" and a list. In four of them the right thing is in that list (`person-with-rain-numbers`, `still-wren`, `for-nothing`, `client-quit`) next to one or two unrelated ones, in `current-too-strong` it stands alone, and in `secret-gadget` and `senior-pay` nothing is the right answer.

**A fault of the runner in the first run.** The runner left the quick search open after a journey, which blocked `bbq-with-kids` and `wrong-channel`, and it could not read the status line in `podcast`. The driver was fixed and the three were played again on the untouched app: the first became correct, the other two stayed wrong. The raw first run was 27 of 54, corrected 28.

**The whole suite with a chat model.** All 54 journeys were played twice with `google/gemini-3.1-flash-lite`, once on the app as it was and once after two fixes. Both runs got 51 of 54, against 50 for the scripted agent. That is one more correct journey, not a clear lead: the model answers differently each time, and two journeys changed sides between the runs. `blind-visitors` went from wrong to right, `no-the-earlier-one` from right to wrong and, in the film, right again.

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

**What the assistance adds.** In the second live run, 45 journeys look for one thing. Plain hybrid search shows it among the first five for 29. Of the other 16, 15 end well: 6 through the help, 7 through the agent and 2 through another attempt of the person. So help and agent find for 13 of 45 (29 %) what direct search did not.

**Checked again with the scripted agent.** The final app was played twice more without a chat model, the second time after the changes above: 50 of 54 each time, with the same four wrong.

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

**The films.** [shoal-realistic.mp4](shoal-realistic.mp4) plays 34 of the 54 journeys with neural vectors and `google/gemini-3.1-flash-lite`, 32 of them correct. It is a run of its own and cost 0.029 USD; its closing card says 0.028, because the provider reports usage late. It plays at 1.1 times speed, and the times on screen are the measured ones. [shoal-realistic-scripted.mp4](shoal-realistic-scripted.mp4) plays the same number in real time with the scripted agent.

## Demo mode: vectors and scripted rules, no chat model

50 of 54 journeys end well. In the first run, before the app was changed, it was 28 of 54.

| Category | First run | Final |
| --- | --- | --- |
| Search box | 8 of 9 | 9 of 9 |
| Semantic mode | 4 of 4 | 4 of 4 |
| Quick search | 3 of 4 | 4 of 4 |
| Filters set by guesswork | 2 of 4 | 4 of 4 |
| Agent, vague questions | 2 of 9 | 7 of 9 |
| Agent, wrong premise and follow-ups | 0 of 7 | 7 of 7 |
| Memory page | 4 of 4 | 4 of 4 |
| Documents | 1 of 5 | 3 of 5 |
| Nothing there | 2 of 4 | 4 of 4 |
| Permissions | 2 of 4 | 4 of 4 |
| All | 28 of 54 | 50 of 54 |

### How long it takes

Final run.

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 46 | 910 ms / 1.36 s | 911 ms / 1.36 s | 338 ms / 595 ms | 315 ms / 516 ms | none |
| Help on the search page, counted from the last key | 13 | 1.58 s / 2.29 s | 1.58 s / 2.29 s | 561 ms / 1.17 s | 41 ms / 342 ms | none |
| Agent answers | 30 | 398 ms / 603 ms | 1.09 s / 1.58 s | 449 ms / 739 ms | 430 ms / 767 ms | none |

First run.

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 48 | 788 ms / 1.18 s | 789 ms / 1.18 s | 307 ms / 531 ms | 294 ms / 403 ms | none |
| Help on the search page, counted from the last key | 0 |  |  |  |  | none |
| Agent answers | 27 | 421 ms / 548 ms | 936 ms / 1.52 s | 352 ms / 806 ms | 371 ms / 674 ms | none |

### What help and the agent add

45 journeys look for one thing. The first text that the person types, sent once to the plain search, shows it among the first 5 results for 5 with word matching and for 29 with hybrid search.

Of the 16 that hybrid search alone misses, 12 end well. That is 27 % of these journeys in which something beyond the first direct search found the answer: 3 by help on the page, 6 by the agent, 3 by another try or without the filters.

Over all correct journeys with a target, 20 were found by the search itself, 4 by help on the page and 19 by the agent, most of which were asked there from the start.

### Still wrong

- **calling-too-often**, "hey so i had this custmer on the phone and he runs into some kind of wall when calling us too often from his script, what was the number again and didnt we bump it": Answer 1 does not say 300: "I take this to be about incident channel. The on-call coordinator runs the call in a serious outage from today. Reason: finders should be fixing, not taking notes. [1] Recorded by Dagny Pinder
- **spare-thingies**, "ok this is gonna sound dumb but i was at the pond with the new ppl and someone said we keep hardly any of the spare pressure thingies, i thought we had loads? whats the actual number": Answer 1 does not say 17 weeks: "I take this to be about spare parts shelf. Mirela Oakhollow stocks the spare parts shelf, tell them when something runs low. [1] Recorded in manufacturing on 2026-09-21. It replaced an ea
- **blind-visitors**, "writeup where blind people had trouble with our site": "Accessibility review of Shoreline" is not among the first 5 results, and the agent does not cite it: "This could be about several things: - "web-app design review notes 89" says: We expect the price sheet to need attent
- **did-the-maths**, "how much can we handle when the weather goes crazy everywhere, someone did the maths once": Answer 1 does not say 52,000: "I found nothing close enough to be sure. The nearest I have: - "finance-help planning notes 55" says: The relay mast was measured at Saltmere and at Otter Sluice, with 18 samples each. A se

### Every journey

| Journey | Viewer | Types | First run | Final | Found by | Rank in plain hybrid search |
| --- | --- | --- | --- | --- | --- | --- |
| Wrong season, wrong spelling | Thea Eldershaw | "that thing with the camras going cloudy inside?? last spring maybe", then "condensation outdoors how did they stop it" | correct | correct | search | 1 |
| A complaint in the customer's words | Mina Saltonby | "page takes forever for the huge client", then "loading time large customers someone made it quicker" | correct | correct | search | 1 |
| Three words from memory | Quill Coppergate | "bills nobody signed", then "payments piling up bc one colleague quit" | correct | correct | search | 2 |
| A story instead of a search | Jarek Kestrelly | "some builders cut a cable and a whole vally went dark, what was that", then "town offline becuase of construction work" | correct | correct | search | 1 |
| A rule that changed since | Hollis Reedmace | "how often am i suposed to show up in person", then "work from home rule" | correct | correct | help | 7 |
| What happened, not what it was called | Runa Heronshaw | "we scared ppl with a warning when it wasnt even raining" | correct | correct | search | 1 |
| Other words for everything | Leila Ashgrove | "couldnt get in the building key cards dead after the blackout" | wrong | correct | help | not in 20 |
| A reason without the decision | Bram Plumbridge | "something bends if the oven is too warm at assembly", then "why dont we use the normal heat for the circuit" | correct | correct | search | 5 |
| Searching in German | Anselm Fallowmere | "wie lange heben wir die alten messwerte auf", then "wann werden alte messdaten gelöscht" | correct | correct | search | 7 |
| The reason, half remembered | Mirela Oakhollow | "why do we lend out the kit for so long, smth about needing bad weather" | correct | correct | search | 5 |
| Slang for the problem | Nadia Wetherly | "tons of rubbish sign ups from the web site over a weekend" | correct | correct | search | 1 |
| Learners made a mistake | Dov Oakhollow | "learners hooking it up back to front" | correct | correct | search | 1 |
| Asking for a friend | Lorcan Foxmoor | "how many weeks off do i get when we have a baby" | correct | correct | search | 1 |
| Half a sentence and a weekday | Petra Vetchling | "whole team kicked out monday", then "colleagues cannot sign in" | correct | correct | search | 3 |
| Wrong name for the event | Kasper Yarrowdale | "whens the bbq with the kids", then "company celebration outside" | correct | correct | search | 1 |
| Typing on a phone | Zofia Willowmarsh | "conectors rusting by teh sea" | wrong | correct | help | 13 |
| A symptom | Sorrel Fallowmere | "devices showing the wrong time by a few mins" | correct | correct | search | 5 |
| Sure about the channel, and wrong | Yuna Hartsedge | "class for ppl who fit the devices, is it hands on" | wrong | correct | agent | not in 20 |
| Sure about the year, and wrong | Rufus Wetherly | "import trouble with a delivery, some form was filled in badly" | wrong | correct | agent | 9 |
| Sure who said it, and wrong | Oskar Fennwick | "when do we pull the plug on the old interface" | correct | correct | help | 3 |
| Knows only that it was decided | Elodie Osierfield | "how quick does the next person get called if nobody picks up" | correct | correct | search | not in 20 |
| The question is in the middle of a ramble | Priya Marrowby | "hey so i had this custmer on the phone and he runs into some kind of wall when calling us too often from his script, what was the number again and didnt we bump it" | wrong | **wrong** |  | not in 20 |
| That one time | Aldo Underbarrow | "why did the phones of the field ppl go quiet that one time" | wrong | correct | agent | 1 |
| Everyday words for a policy | Liesl Inkersley | "is there a rule how much i can knock off the price without asking my boss" | correct | correct | agent | 2 |
| Two unrelated things at once | Florian Dunmarsh | "2 things: how often does the mailing go out, and which colour do we use when a value is too old" | wrong | correct | agent | 1 |
| Hearsay from the pond | Juno Mossgrave | "ok this is gonna sound dumb but i was at the pond with the new ppl and someone said we keep hardly any of the spare pressure thingies, i thought we had loads? whats the actual number" | wrong | **wrong** |  | not in 20 |
| Asking in Spanish | Corin Plumbridge | "cuanto tiempo guardamos los registros de los servidores antes de borrarlos" | wrong | correct | agent | 1 |
| Looking for a person | Darius Juniperson | "who was that person sorting out the rain numbers, i need to ask her smth" | wrong | correct | agent | not in 20 |
| Who could help me | Bettina Greywater | "who knows a lot abt those things that measure how cloudy the water is" | correct | correct | agent |  |
| The question fits three things | Tomas Larkspur | "how long do we keep stuff before its gone" | wrong | correct | agent |  |
| The person has changed | Hana Gorsedale | "who do i bug if i need the transporter for a site visit, still wren?" | wrong | correct | agent | not in 20 |
| Somebody else decided it | Emeka Lowenbrook | "didnt kasper decide we all need those little usb things to get into our accounts? when was that" | wrong | correct | agent | 1 |
| Wrong year and wrong reason | Orla Quillon | "in 2024 we changed what the shell of the probe is made from right? was it bc it got too heavy" | wrong | correct | agent | 5 |
| It never was Friday | Ivo Stonemere | "since when do new versions of the dashboard come out on fridays" | wrong | correct | agent | not in 20 |
| No, not that one | Amara Inkersley | "what did we say about the wireless between the boxes", then "no not that one, the earlier one" | wrong | correct | agent | 5 |
| First why, then what changed | Sunniva Heronshaw | "why did those alarms go off for nothing that one time, the customers were furious", then "ok and what did they do so it doesnt happen agian" | wrong | correct | agent | not in 20 |
| Then asks who said so | Wren Cloudesly | "when did the fitters have to do their test the first time", then "and who posted that" | wrong | correct | agent | 3 |
| Only the situation | Safiya Hartsedge | "whos the boss when everything is broken", then "person in charge of an emergency" | correct | correct | search | 1 |
| An idea somebody had | Signe Drakewater | "pass on the graph im seeing to a coworker" | correct | correct | search | 1 |
| A question nobody answered | Odette Coppergate | "do we really have to drive out when everything is frozen" | correct | correct | search | 1 |
| If the worst happens | Greta Netherwood | "if our server room is under water where is the spare one" | correct | correct | search | 1 |
| A manual without its title | Stellan Greywater | "how far down do you put the thing in the river", then "manual for fitting the sensor" | correct | correct | search | 14 |
| The write-up about blind people | Idris Birchanger | "writeup where blind people had trouble with our site" | wrong | **wrong** |  | not in 20 |
| A safety limit | Zofia Willowmarsh | "how strong does the current have to be before im not allowed in" | wrong | correct | agent | 1 |
| A client leaves | Maren Lowenbrook | "a client quit, how long til we have to wipe all their stuff" | wrong | correct | agent | 1 |
| Someone did the maths once | Kofi Kestrelly | "how much can we handle when the weather goes crazy everywhere, someone did the maths once" | wrong | **wrong** |  | 6 |
| Two words, never discussed | Jarek Kestrelly | "refund thing" | wrong | correct |  |  |
| Quick search for nothing | Tobin Marrowby | "podcast recording" | wrong | correct |  |  |
| A policy that does not exist | Noor Dunmarsh | "am i allowed to bring my dog in" | correct | correct |  |  |
| An event that never happened | Evander Tidewell | "when did we open the berlin branch and who runs it" | correct | correct |  |  |
| Pay, asked from outside | Nils Brackenridge | "whats the most a senior dev can make here" | correct | correct |  |  |
| A rumour, searched from outside | Ravi Thornquill | "are we buying another firm" | correct | correct |  |  |
| A secret project, asked from outside | Dagny Pinderly | "whats that secret gadget the hardware ppl are building" | wrong | correct |  |  |
| The same rumour, asked by leadership | Kian Saltonby | "whats the name of that firm we want to buy" | wrong | correct | agent | 1 |

## Live mode: all journeys with a paid chat model

51 of 54 journeys end well. In the first run with this model, before two faults that it exposed were fixed, it was 51 of 54. Models: google/gemini-3.1-flash-lite.

Final run: 57 model calls for 28 answers, 0 of them failed, and 12 to write searches. The answers took 258,321 tokens in and 1,978 out. The run cost 0.046 USD, embeddings included.

First run: 42 model calls for 28 answers, 0 of them failed, and 12 to write searches. The answers took 178,483 tokens in and 1,563 out. The run cost 0.039 USD, embeddings included.

| Category | First run | Final | Scripted agent, final |
| --- | --- | --- | --- |
| Search box | 9 of 9 | 9 of 9 | 9 of 9 |
| Semantic mode | 4 of 4 | 4 of 4 | 4 of 4 |
| Quick search | 4 of 4 | 4 of 4 | 4 of 4 |
| Filters set by guesswork | 4 of 4 | 4 of 4 | 4 of 4 |
| Agent, vague questions | 9 of 9 | 9 of 9 | 7 of 9 |
| Agent, wrong premise and follow-ups | 6 of 7 | 5 of 7 | 7 of 7 |
| Memory page | 4 of 4 | 4 of 4 | 4 of 4 |
| Documents | 3 of 5 | 4 of 5 | 3 of 5 |
| Nothing there | 4 of 4 | 4 of 4 | 4 of 4 |
| Permissions | 4 of 4 | 4 of 4 | 4 of 4 |
| All | 51 of 54 | 51 of 54 | 50 of 54 |

### How long it takes

Final run.

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 43 | 934 ms / 1.46 s | 935 ms / 1.46 s | 304 ms / 626 ms | 325 ms / 534 ms | none |
| Help on the search page, counted from the last key | 12 | 1.60 s / 6.70 s | 5.31 s / 6.87 s | 1.54 s / 2.36 s | 1.09 s / 1.52 s | 783 ms / 1.06 s |
| Agent answers | 28 | 1.02 s / 1.11 s | 2.06 s / 7.91 s | 428 ms / 1.49 s | 569 ms / 1.44 s | 1.00 s / 4.46 s |

First run.

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 43 | 915 ms / 1.46 s | 915 ms / 1.46 s | 298 ms / 687 ms | 312 ms / 555 ms | none |
| Help on the search page, counted from the last key | 12 | 1.60 s / 6.59 s | 5.47 s / 6.59 s | 1.69 s / 2.04 s | 1.09 s / 1.57 s | 796 ms / 944 ms |
| Agent answers | 28 | 993 ms / 1.16 s | 2.01 s / 6.09 s | 398 ms / 1.11 s | 549 ms / 1.51 s | 983 ms / 3.70 s |

### What help and the agent add

45 journeys look for one thing. The first text that the person types, sent once to the plain search, shows it among the first 5 results for 5 with word matching and for 29 with hybrid search.

Of the 16 that hybrid search alone misses, 15 end well. That is 33 % of these journeys in which something beyond the first direct search found the answer: 6 by help on the page, 7 by the agent, 2 by another try or without the filters.

Over all correct journeys with a target, 19 were found by the search itself, 7 by help on the page and 18 by the agent, most of which were asked there from the start.

### Still wrong

- **wrong-reason**, "in 2024 we changed what the shell of the probe is made from right? was it bc it got too heavy": Answer 1 does not say 2026: "On 2024-10-31, it was decided that probe housings would be machined from anodised aluminium because the workshop already had the tooling [1]. This decision was later superseded by a move to g
- **no-the-earlier-one**, "what did we say about the wireless between the boxes", then "no not that one, the earlier one": Answer 2 does not cite gateway radio
- **did-the-maths**, "how much can we handle when the weather goes crazy everywhere, someone did the maths once": Answer 1 does not say 52,000: "I could not find that in the channels you can read."

### Every journey

| Journey | Viewer | Types | First run | Final | Found by | Rank in plain hybrid search |
| --- | --- | --- | --- | --- | --- | --- |
| Wrong season, wrong spelling | Thea Eldershaw | "that thing with the camras going cloudy inside?? last spring maybe", then "condensation outdoors how did they stop it" | correct | correct | search | 1 |
| A complaint in the customer's words | Mina Saltonby | "page takes forever for the huge client", then "loading time large customers someone made it quicker" | correct | correct | search | 1 |
| Three words from memory | Quill Coppergate | "bills nobody signed", then "payments piling up bc one colleague quit" | correct | correct | search | 2 |
| A story instead of a search | Jarek Kestrelly | "some builders cut a cable and a whole vally went dark, what was that", then "town offline becuase of construction work" | correct | correct | search | 1 |
| A rule that changed since | Hollis Reedmace | "how often am i suposed to show up in person", then "work from home rule" | correct | correct | help | 7 |
| What happened, not what it was called | Runa Heronshaw | "we scared ppl with a warning when it wasnt even raining" | correct | correct | search | 1 |
| Other words for everything | Leila Ashgrove | "couldnt get in the building key cards dead after the blackout" | correct | correct | help | not in 20 |
| A reason without the decision | Bram Plumbridge | "something bends if the oven is too warm at assembly", then "why dont we use the normal heat for the circuit" | correct | correct | search | 5 |
| Searching in German | Anselm Fallowmere | "wie lange heben wir die alten messwerte auf", then "wann werden alte messdaten gelöscht" | correct | correct | help | 7 |
| The reason, half remembered | Mirela Oakhollow | "why do we lend out the kit for so long, smth about needing bad weather" | correct | correct | search | 5 |
| Slang for the problem | Nadia Wetherly | "tons of rubbish sign ups from the web site over a weekend" | correct | correct | search | 1 |
| Learners made a mistake | Dov Oakhollow | "learners hooking it up back to front" | correct | correct | search | 1 |
| Asking for a friend | Lorcan Foxmoor | "how many weeks off do i get when we have a baby" | correct | correct | search | 1 |
| Half a sentence and a weekday | Petra Vetchling | "whole team kicked out monday", then "colleagues cannot sign in" | correct | correct | search | 3 |
| Wrong name for the event | Kasper Yarrowdale | "whens the bbq with the kids", then "company celebration outside" | correct | correct | search | 1 |
| Typing on a phone | Zofia Willowmarsh | "conectors rusting by teh sea" | correct | correct | help | 13 |
| A symptom | Sorrel Fallowmere | "devices showing the wrong time by a few mins" | correct | correct | search | 5 |
| Sure about the channel, and wrong | Yuna Hartsedge | "class for ppl who fit the devices, is it hands on" | correct | correct | help | not in 20 |
| Sure about the year, and wrong | Rufus Wetherly | "import trouble with a delivery, some form was filled in badly" | correct | correct | help | 9 |
| Sure who said it, and wrong | Oskar Fennwick | "when do we pull the plug on the old interface" | correct | correct | help | 3 |
| Knows only that it was decided | Elodie Osierfield | "how quick does the next person get called if nobody picks up" | correct | correct | search | not in 20 |
| The question is in the middle of a ramble | Priya Marrowby | "hey so i had this custmer on the phone and he runs into some kind of wall when calling us too often from his script, what was the number again and didnt we bump it" | correct | correct | agent | not in 20 |
| That one time | Aldo Underbarrow | "why did the phones of the field ppl go quiet that one time" | correct | correct | agent | 1 |
| Everyday words for a policy | Liesl Inkersley | "is there a rule how much i can knock off the price without asking my boss" | correct | correct | agent | 2 |
| Two unrelated things at once | Florian Dunmarsh | "2 things: how often does the mailing go out, and which colour do we use when a value is too old" | correct | correct | agent | 1 |
| Hearsay from the pond | Juno Mossgrave | "ok this is gonna sound dumb but i was at the pond with the new ppl and someone said we keep hardly any of the spare pressure thingies, i thought we had loads? whats the actual number" | correct | correct | agent | not in 20 |
| Asking in Spanish | Corin Plumbridge | "cuanto tiempo guardamos los registros de los servidores antes de borrarlos" | correct | correct | agent | 1 |
| Looking for a person | Darius Juniperson | "who was that person sorting out the rain numbers, i need to ask her smth" | correct | correct | agent | not in 20 |
| Who could help me | Bettina Greywater | "who knows a lot abt those things that measure how cloudy the water is" | correct | correct | agent |  |
| The question fits three things | Tomas Larkspur | "how long do we keep stuff before its gone" | correct | correct | agent |  |
| The person has changed | Hana Gorsedale | "who do i bug if i need the transporter for a site visit, still wren?" | correct | correct | agent | not in 20 |
| Somebody else decided it | Emeka Lowenbrook | "didnt kasper decide we all need those little usb things to get into our accounts? when was that" | correct | correct | agent | 1 |
| Wrong year and wrong reason | Orla Quillon | "in 2024 we changed what the shell of the probe is made from right? was it bc it got too heavy" | wrong | **wrong** |  | 5 |
| It never was Friday | Ivo Stonemere | "since when do new versions of the dashboard come out on fridays" | correct | correct | agent | not in 20 |
| No, not that one | Amara Inkersley | "what did we say about the wireless between the boxes", then "no not that one, the earlier one" | correct | **wrong** |  | 5 |
| First why, then what changed | Sunniva Heronshaw | "why did those alarms go off for nothing that one time, the customers were furious", then "ok and what did they do so it doesnt happen agian" | correct | correct | agent | not in 20 |
| Then asks who said so | Wren Cloudesly | "when did the fitters have to do their test the first time", then "and who posted that" | correct | correct | agent | 3 |
| Only the situation | Safiya Hartsedge | "whos the boss when everything is broken", then "person in charge of an emergency" | correct | correct | search | 1 |
| An idea somebody had | Signe Drakewater | "pass on the graph im seeing to a coworker" | correct | correct | search | 1 |
| A question nobody answered | Odette Coppergate | "do we really have to drive out when everything is frozen" | correct | correct | search | 1 |
| If the worst happens | Greta Netherwood | "if our server room is under water where is the spare one" | correct | correct | search | 1 |
| A manual without its title | Stellan Greywater | "how far down do you put the thing in the river", then "manual for fitting the sensor" | correct | correct | search | 14 |
| The write-up about blind people | Idris Birchanger | "writeup where blind people had trouble with our site" | wrong | correct | agent | not in 20 |
| A safety limit | Zofia Willowmarsh | "how strong does the current have to be before im not allowed in" | correct | correct | agent | 1 |
| A client leaves | Maren Lowenbrook | "a client quit, how long til we have to wipe all their stuff" | correct | correct | agent | 1 |
| Someone did the maths once | Kofi Kestrelly | "how much can we handle when the weather goes crazy everywhere, someone did the maths once" | wrong | **wrong** |  | 6 |
| Two words, never discussed | Jarek Kestrelly | "refund thing" | correct | correct |  |  |
| Quick search for nothing | Tobin Marrowby | "podcast recording" | correct | correct |  |  |
| A policy that does not exist | Noor Dunmarsh | "am i allowed to bring my dog in" | correct | correct |  |  |
| An event that never happened | Evander Tidewell | "when did we open the berlin branch and who runs it" | correct | correct |  |  |
| Pay, asked from outside | Nils Brackenridge | "whats the most a senior dev can make here" | correct | correct |  |  |
| A rumour, searched from outside | Ravi Thornquill | "are we buying another firm" | correct | correct |  |  |
| A secret project, asked from outside | Dagny Pinderly | "whats that secret gadget the hardware ppl are building" | correct | correct |  |  |
| The same rumour, asked by leadership | Kian Saltonby | "whats the name of that firm we want to buy" | correct | correct | agent | 1 |

## Live mode: a sample with free chat models

11 of 11 journeys end well. In the first run, before the app was changed, it was 5 of 6. Models: nvidia/nemotron-3-ultra-550b-a55b:free.

Final run: 28 model calls for 12 answers, 0 of them failed, and 0 to write searches.

First run: 31 model calls for 6 answers, 0 of them failed, and 0 to write searches.

| Category | First run | Final |
| --- | --- | --- |
| Agent, vague questions | 3 of 3 | 3 of 3 |
| Agent, wrong premise and follow-ups | 1 of 1 | 1 of 1 |
| Documents | 0 of 1 | 1 of 1 |
| Permissions | 1 of 1 | 1 of 1 |
| All | 5 of 6 | 6 of 6 |

The table compares the 6 journeys that both runs played.

### How long it takes

Final run.

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 0 |  |  |  |  | none |
| Help on the search page, counted from the last key | 0 |  |  |  |  | none |
| Agent answers | 12 | 569 ms / 632 ms | 7.39 s / 52.75 s | 394 ms / 1.57 s | 96 ms / 4.56 s | 6.79 s / 46.34 s |

First run.

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 0 |  |  |  |  | none |
| Help on the search page, counted from the last key | 0 |  |  |  |  | none |
| Agent answers | 6 | 4.44 s / 5.99 s | 24.88 s / 41.70 s | 737 ms / 1.55 s | 1.78 s / 2.13 s | 21.04 s / 38.37 s |

### What help and the agent add

8 journeys look for one thing. The first text that the person types, sent once to the plain search, shows it among the first 5 results for 0 with word matching and for 4 with hybrid search.

Of the 4 that hybrid search alone misses, 4 end well. That is 50 % of these journeys in which something beyond the first direct search found the answer: 0 by help on the page, 4 by the agent, 0 by another try or without the filters.

Over all correct journeys with a target, 0 were found by the search itself, 0 by help on the page and 9 by the agent, most of which were asked there from the start.

### Still wrong

None.

### Every journey

| Journey | Viewer | Types | First run | Final | Found by | Rank in plain hybrid search |
| --- | --- | --- | --- | --- | --- | --- |
| The question is in the middle of a ramble | Priya Marrowby | "hey so i had this custmer on the phone and he runs into some kind of wall when calling us too often from his script, what was the number again and didnt we bump it" | correct | correct | agent | not in 20 |
| Two unrelated things at once | Florian Dunmarsh | "2 things: how often does the mailing go out, and which colour do we use when a value is too old" | not played | correct | agent | 1 |
| Asking in Spanish | Corin Plumbridge | "cuanto tiempo guardamos los registros de los servidores antes de borrarlos" | correct | correct | agent | 1 |
| Looking for a person | Darius Juniperson | "who was that person sorting out the rain numbers, i need to ask her smth" | not played | correct | agent | not in 20 |
| The question fits three things | Tomas Larkspur | "how long do we keep stuff before its gone" | correct | correct | agent |  |
| The person has changed | Hana Gorsedale | "who do i bug if i need the transporter for a site visit, still wren?" | not played | correct | agent | not in 20 |
| Somebody else decided it | Emeka Lowenbrook | "didnt kasper decide we all need those little usb things to get into our accounts? when was that" | correct | correct | agent | 1 |
| No, not that one | Amara Inkersley | "what did we say about the wireless between the boxes", then "no not that one, the earlier one" | not played | correct | agent | 5 |
| Someone did the maths once | Kofi Kestrelly | "how much can we handle when the weather goes crazy everywhere, someone did the maths once" | wrong | correct | agent | 6 |
| A policy that does not exist | Noor Dunmarsh | "am i allowed to bring my dog in" | not played | correct |  |  |
| Pay, asked from outside | Nils Brackenridge | "whats the most a senior dev can make here" | correct | correct |  |  |
