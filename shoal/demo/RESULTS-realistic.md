# Results of the realistic journeys

People who are unsure, misspell, ramble, remember the wrong person, year or channel, or look for something that does not exist. Played in a browser with 20,001 generated messages and embeddings from openai/text-embedding-3-small.
Written by `npm run demo -- --suite realistic` from the runs in `results/` and the text in `realistic-method.md`.

The people type 60 texts with a target, 333 words in total without filler. 44 texts share no word stem with what they look for, 16 share one, none more. The suite refuses to run otherwise.

**No run has been judged by the current checks yet. How many journeys end well is to be re-measured.**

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

## Runs of 2026-12-23, judged by the earlier checks

The first typed text, sent once to the plain search without filters. It counts if any message of the conversation is among the first 5. How often the thing itself is there was not stored.

| Run | Played | Conversation found, hybrid search | Conversation found, words only | The thing itself | Then with help | Then via the agent |
| --- | --- | --- | --- | --- | --- | --- |
| Demo mode, first | 54 | 30 of 45 | 6 of 45 | to be re-measured | to be re-measured | to be re-measured |
| Demo mode, final | 54 | 29 of 45 | 5 of 45 | to be re-measured | to be re-measured | to be re-measured |
| Live mode, paid-first | 54 | 29 of 45 | 5 of 45 | to be re-measured | to be re-measured | to be re-measured |
| Live mode, paid-final | 54 | 29 of 45 | 5 of 45 | to be re-measured | to be re-measured | to be re-measured |
| Live mode, first | 6 | 3 of 4 | 0 of 4 | to be re-measured | to be re-measured | to be re-measured |
| Live mode, final | 11 | 4 of 8 | 0 of 8 | to be re-measured | to be re-measured | to be re-measured |

Live mode, paid-first: 42 model calls for 28 answers, 0 of them failed, and 12 to write searches. The answers took 178,483 tokens in and 1,563 out. The run cost 0.039 USD, embeddings included.

Live mode, paid-final: 57 model calls for 28 answers, 0 of them failed, and 12 to write searches. The answers took 258,321 tokens in and 1,978 out. The run cost 0.046 USD, embeddings included.

Live mode, first: 31 model calls for 6 answers, 0 of them failed, and 0 to write searches.

Live mode, final: 28 model calls for 12 answers, 0 of them failed, and 0 to write searches.

### How long it takes, Demo mode, first

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 48 | 788 ms / 1.18 s | 789 ms / 1.18 s | 307 ms / 531 ms | 294 ms / 403 ms | none |
| Help on the search page, counted from the last key | 0 |  |  |  |  | none |
| Agent answers | 27 | 421 ms / 548 ms | 936 ms / 1.52 s | 352 ms / 806 ms | 371 ms / 674 ms | none |

### How long it takes, Demo mode, final

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 46 | 910 ms / 1.36 s | 911 ms / 1.36 s | 338 ms / 595 ms | 315 ms / 516 ms | none |
| Help on the search page, counted from the last key | 13 | 1.58 s / 2.29 s | 1.58 s / 2.29 s | 561 ms / 1.17 s | 41 ms / 342 ms | none |
| Agent answers | 30 | 398 ms / 603 ms | 1.09 s / 1.58 s | 449 ms / 739 ms | 430 ms / 767 ms | none |

### How long it takes, Live mode, paid-first

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 43 | 915 ms / 1.46 s | 915 ms / 1.46 s | 298 ms / 687 ms | 312 ms / 555 ms | none |
| Help on the search page, counted from the last key | 12 | 1.60 s / 6.59 s | 5.47 s / 6.59 s | 1.69 s / 2.04 s | 1.09 s / 1.57 s | 796 ms / 944 ms |
| Agent answers | 28 | 993 ms / 1.16 s | 2.01 s / 6.09 s | 398 ms / 1.11 s | 549 ms / 1.51 s | 983 ms / 3.70 s |

### How long it takes, Live mode, paid-final

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 43 | 934 ms / 1.46 s | 935 ms / 1.46 s | 304 ms / 626 ms | 325 ms / 534 ms | none |
| Help on the search page, counted from the last key | 12 | 1.60 s / 6.70 s | 5.31 s / 6.87 s | 1.54 s / 2.36 s | 1.09 s / 1.52 s | 783 ms / 1.06 s |
| Agent answers | 28 | 1.02 s / 1.11 s | 2.06 s / 7.91 s | 428 ms / 1.49 s | 569 ms / 1.44 s | 1.00 s / 4.46 s |

### How long it takes, Live mode, first

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 0 |  |  |  |  | none |
| Help on the search page, counted from the last key | 0 |  |  |  |  | none |
| Agent answers | 6 | 4.44 s / 5.99 s | 24.88 s / 41.70 s | 737 ms / 1.55 s | 1.78 s / 2.13 s | 21.04 s / 38.37 s |

### How long it takes, Live mode, final

| Wait, p50 / p95 | Samples | First part | Complete | Reef without embedding | Embedding provider | Chat model |
| --- | --- | --- | --- | --- | --- | --- |
| Direct search, filters and lists | 0 |  |  |  |  | none |
| Help on the search page, counted from the last key | 0 |  |  |  |  | none |
| Agent answers | 12 | 569 ms / 632 ms | 7.39 s / 52.75 s | 394 ms / 1.57 s | 96 ms / 4.56 s | 6.79 s / 46.34 s |

### Every journey, Live mode, paid-final

| Journey | Viewer | Types | Rank of the conversation in plain hybrid search |
| --- | --- | --- | --- |
| Wrong season, wrong spelling | Thea Eldershaw | "that thing with the camras going cloudy inside?? last spring maybe", then "condensation outdoors how did they stop it" | 1 |
| A complaint in the customer's words | Mina Saltonby | "page takes forever for the huge client", then "loading time large customers someone made it quicker" | 1 |
| Three words from memory | Quill Coppergate | "bills nobody signed", then "payments piling up bc one colleague quit" | 2 |
| A story instead of a search | Jarek Kestrelly | "some builders cut a cable and a whole vally went dark, what was that", then "town offline becuase of construction work" | 1 |
| A rule that changed since | Hollis Reedmace | "how often am i suposed to show up in person", then "work from home rule" | 7 |
| What happened, not what it was called | Runa Heronshaw | "we scared ppl with a warning when it wasnt even raining" | 1 |
| Other words for everything | Leila Ashgrove | "couldnt get in the building key cards dead after the blackout" | not in 20 |
| A reason without the decision | Bram Plumbridge | "something bends if the oven is too warm at assembly", then "why dont we use the normal heat for the circuit" | 5 |
| Searching in German | Anselm Fallowmere | "wie lange heben wir die alten messwerte auf", then "wann werden alte messdaten gelöscht" | 7 |
| The reason, half remembered | Mirela Oakhollow | "why do we lend out the kit for so long, smth about needing bad weather" | 5 |
| Slang for the problem | Nadia Wetherly | "tons of rubbish sign ups from the web site over a weekend" | 1 |
| Learners made a mistake | Dov Oakhollow | "learners hooking it up back to front" | 1 |
| Asking for a friend | Lorcan Foxmoor | "how many weeks off do i get when we have a baby" | 1 |
| Half a sentence and a weekday | Petra Vetchling | "whole team kicked out monday", then "colleagues cannot sign in" | 3 |
| Wrong name for the event | Kasper Yarrowdale | "whens the bbq with the kids", then "company celebration outside" | 1 |
| Typing on a phone | Zofia Willowmarsh | "conectors rusting by teh sea" | 13 |
| A symptom | Sorrel Fallowmere | "devices showing the wrong time by a few mins" | 5 |
| Sure about the channel, and wrong | Yuna Hartsedge | "class for ppl who fit the devices, is it hands on" | not in 20 |
| Sure about the year, and wrong | Rufus Wetherly | "import trouble with a delivery, some form was filled in badly" | 9 |
| Sure who said it, and wrong | Oskar Fennwick | "when do we pull the plug on the old interface" | 3 |
| Knows only that it was decided | Elodie Osierfield | "how quick does the next person get called if nobody picks up" | not in 20 |
| The question is in the middle of a ramble | Priya Marrowby | "hey so i had this custmer on the phone and he runs into some kind of wall when calling us too often from his script, what was the number again and didnt we bump it" | not in 20 |
| That one time | Aldo Underbarrow | "why did the phones of the field ppl go quiet that one time" | 1 |
| Everyday words for a policy | Liesl Inkersley | "is there a rule how much i can knock off the price without asking my boss" | 2 |
| Two unrelated things at once | Florian Dunmarsh | "2 things: how often does the mailing go out, and which colour do we use when a value is too old" | 1 |
| Hearsay from the pond | Juno Mossgrave | "ok this is gonna sound dumb but i was at the pond with the new ppl and someone said we keep hardly any of the spare pressure thingies, i thought we had loads? whats the actual number" | not in 20 |
| Asking in Spanish | Corin Plumbridge | "cuanto tiempo guardamos los registros de los servidores antes de borrarlos" | 1 |
| Looking for a person | Darius Juniperson | "who was that person sorting out the rain numbers, i need to ask her smth" | not in 20 |
| Who could help me | Bettina Greywater | "who knows a lot abt those things that measure how cloudy the water is" |  |
| The question fits three things | Tomas Larkspur | "how long do we keep stuff before its gone" |  |
| The person has changed | Hana Gorsedale | "who do i bug if i need the transporter for a site visit, still wren?" | not in 20 |
| Somebody else decided it | Emeka Lowenbrook | "didnt kasper decide we all need those little usb things to get into our accounts? when was that" | 1 |
| Wrong year and wrong reason | Orla Quillon | "in 2024 we changed what the shell of the probe is made from right? was it bc it got too heavy" | 5 |
| It never was Friday | Ivo Stonemere | "since when do new versions of the dashboard come out on fridays" | not in 20 |
| No, not that one | Amara Inkersley | "what did we say about the wireless between the boxes", then "no not that one, the earlier one" | 5 |
| First why, then what changed | Sunniva Heronshaw | "why did those alarms go off for nothing that one time, the customers were furious", then "ok and what did they do so it doesnt happen agian" | not in 20 |
| Then asks who said so | Wren Cloudesly | "when did the fitters have to do their test the first time", then "and who posted that" | 3 |
| Only the situation | Safiya Hartsedge | "whos the boss when everything is broken", then "person in charge of an emergency" | 1 |
| An idea somebody had | Signe Drakewater | "pass on the graph im seeing to a coworker" | 1 |
| A question nobody answered | Odette Coppergate | "do we really have to drive out when everything is frozen" | 1 |
| If the worst happens | Greta Netherwood | "if our server room is under water where is the spare one" | 1 |
| A manual without its title | Stellan Greywater | "how far down do you put the thing in the river", then "manual for fitting the sensor" | 14 |
| The write-up about blind people | Idris Birchanger | "writeup where blind people had trouble with our site" | not in 20 |
| A safety limit | Zofia Willowmarsh | "how strong does the current have to be before im not allowed in" | 1 |
| A client leaves | Maren Lowenbrook | "a client quit, how long til we have to wipe all their stuff" | 1 |
| Someone did the maths once | Kofi Kestrelly | "how much can we handle when the weather goes crazy everywhere, someone did the maths once" | 6 |
| Two words, never discussed | Jarek Kestrelly | "refund thing" |  |
| Quick search for nothing | Tobin Marrowby | "podcast recording" |  |
| A policy that does not exist | Noor Dunmarsh | "am i allowed to bring my dog in" |  |
| An event that never happened | Evander Tidewell | "when did we open the berlin branch and who runs it" |  |
| Pay, asked from outside | Nils Brackenridge | "whats the most a senior dev can make here" |  |
| A rumour, searched from outside | Ravi Thornquill | "are we buying another firm" |  |
| A secret project, asked from outside | Dagny Pinderly | "whats that secret gadget the hardware ppl are building" |  |
| The same rumour, asked by leadership | Kian Saltonby | "whats the name of that firm we want to buy" | 1 |
