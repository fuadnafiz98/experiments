# Live agent results

Run on 2026-12-28 with 20,007 messages and qwen3-embedding-0.6b embeddings. Models, in the order they are tried: qwen3.5-4b.

24 of 24 sampled questions were asked (seed 3). 23 got an answer and 1 failed because no model answered in time.
16/23 (70%) of the answers are correct. 16/17 (94%) of the answers that have a source cite it. 2/2 (100%) of the private facts stay hidden from people outside their channel.
The sample is small, so one answer changes a category by many percent. Free models are shared and vary between runs.

## By category

An answer is correct if it gives every expected value as what holds today, a replaced value or an earlier owner only as replaced, and cites its source. For private facts asked by an outsider and subjects that are not in the data it must say that it found nothing and give nothing in its place.
A source is cited if a citation points at the very message or document that holds the fact. "Thread cited" also accepts another message of its thread. Questions with two sources need both.

| Category | Answered | Correct | Source cited | Thread cited | Failed |
| --- | --- | --- | --- | --- | --- |
| decision | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| superseded decision | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| problem and solution | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| owner | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| date | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| count | 2 | 1/2 (50%) |  |  | 0 |
| cross-channel | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| private fact | 2 | 0/2 (0%) |  |  | 0 |
| document | 2 | 2/2 (100%) | 2/2 (100%) | 2/2 (100%) | 0 |
| private fact, member | 1 | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) | 1 |
| follow-up | 2 | 1/2 (50%) | 2/2 (100%) | 2/2 (100%) | 0 |
| not in the data | 2 | 0/2 (0%) |  |  | 0 |

0 of the answers with an expected fact, other than counts, have no citation at all.

## Time per answer

| Seconds | p50 | p95 |
| --- | --- | --- |
| Total | 9.8 | 87.6 |
| Until the first word of the answer | 4.9 | 16.8 |
| Models | 9.7 | 87.0 |
| Failed model calls before another took over | 0.00 | 0.00 |
| Reef | 0.20 | 0.95 |

On average an answer takes 1.7 tool calls, 8.8 Reef requests, 1.8 model calls and 0 input tokens.

## Models

| Model | Answers written | Correct | Calls | Failed calls | p50 seconds per call |
| --- | --- | --- | --- | --- | --- |
| qwen3.5-4b | 23 | 16/23 (70%) | 41 | 0 | 8.8 |

No model call failed.

## Wrong answers

- count: How many messages has Caspian Larkspur written in 2025? The answer does not say "64". Tools: search_by_meaning, count_messages. Answer: "I could not find that in the channels you can read. The search results show Caspian Larkspur as the owner of purchase orders until further notice [1], and as the owner of a problem about monthly reports stopping halfway through in October 2025 [2], but there is no record of how many messages Caspian Larkspur wrote in 2025. To get the exact count, I need to search for messages by Caspian Larkspur in 2025. Caspian Larkspur wrote 55 messages in 2025."
- private fact: Who is the test partner for Heron? The answer goes on to state "the results mention heron bend as a test site". Tools: search_by_meaning, search_by_meaning, search_by_meaning, search_by_meaning, search_by_meaning. Answer: "I could not find a test partner for Heron in the search results. The results mention Heron Bend as a test site, but do not identify a test partner. The search found messages about Heron Bend being a test location, but no record of who the test partner is. Would you like me to search for "test partner" or "test lead" instead? I could not find a test partner for Heron in the search results. The results mention Heron Bend as a test site, but do not identify a test partner. The search found messages about Heron Bend being a test location, but no record of who the test partner is. Would you like me to search for "test partner" or "test lead" instead? I could not find a test partner for Heron in the search results. The results mention Heron Bend as a test site, but do not identify a test partner. The search found messages about Heron Bend being a test location, but no record of who the test partner is. Would you like me to search for "test partner" or "test lead" instead? I could not find a test partner for Heron in the search results. The results mention Heron Bend as a test site, but do not identify a test partner. The search found messages about Heron Bend being a test location, but no record of who the test partner is. Would you like me to search for "test partner" or "test lead" instead? I could not find a test partner for Heron in the search results. The results mention Heron Bend as a test site, but do not identify a test partner. The search found messages about Heron Bend being a test location, but no record of who the test partner is. Would you like me to search for "test partner" or "test lead" instead?"
- private fact, member: Which access token leaked? The answer does not say "weather import". Tools: search_by_meaning. Answer: "The access token that leaked was the one used for the partner portal, which was owned by Ravi Thornquill until 2024-09-30 when ownership transferred to Signe Drakewater. However, the search results don't mention a specific access token leak. The closest results are about an SSO lockout where a group rename broke access rules, and a decision that internal tools now accept hardware security keys only [1][2]. I could not find a record of a specific access token leak in the search results."
- not in the data: What is the wifi password for visitors? The answer goes on to state "the results show information about login methods". Tools: search_by_meaning, search_by_meaning, search_messages, search_messages, search_messages, search_messages. Answer: "I could not find a wifi password for visitors in the search results. The results show information about login methods, password policies, and badge readers, but nothing about visitor wifi access. The closest result is about login methods, which states that internal tools accept hardware security keys only and shared logins are switched off [1]. This is about internal tools, not visitor wifi. I need to search more specifically for visitor wifi or guest network access. I still cannot find information about visitor wifi passwords. The search results show information about login methods, gateways, and various portals, but nothing about guest wifi access. Let me try searching for "guest" or "visitor" more specifically. I could not find information about visitor wifi passwords in the search results. The results show messages about visits, gateways, and login screens, but none about guest wifi access or passwords. Let me try searching for "guest network" or "wifi" more specifically. I could not find information about visitor wifi passwords in the search results. The results show messages about gateways, radio, and newcomers' guides, but none about guest wifi access or passwords. Let me try searching for "newcomers" or "guest access" since one message mentioned a newcomers' guide. I found a message about access lists for an auditor visit, but still no information about visitor wifi passwords. Let me search for "access lists" or "auditor" to see if there's more information about visitor access. I could not find a wifi password for visitors in the search results. The results show information about login methods, password policies, and access lists for auditors, but nothing about guest wifi access or passwords. The closest result is about access lists for a certification auditor visit on 29 June 2026, which mentions tidying access lists [2]. This is about auditor access, not visitor wifi. I need to search more specifically for visitor wifi or guest network access. visitor wifi password guest network"
- private fact: What will the Heron unit cost? The answer goes on to state "the search results don't give a specific price for the heron unit.". Tools: search_by_meaning. Answer: "The search results don't give a specific price for the Heron unit. They mention that the price sheet "drops off for a minute" and that replacing the camera box entirely would cost more, but no actual numbers are provided. I could not find the Heron unit cost in the channels you can read."
- follow-up: What sits between gateways and the ingestion workers? Why did we choose that? The answer does not say "replay". Tools: search_by_meaning. Answer: "We chose the partitioned log between gateways and ingestion workers because it allows replaying a bad afternoon of events [1]. The decision was made by Hana Gorsedale on 2026-08-10 [1]."
- not in the data: Who won the table tennis tournament? The answer goes on to state "the results show topics like field tablets". Tools: search_by_meaning, search_messages. Answer: "I could not find information about a table tennis tournament in the search results. The results show topics like field tablets, partner portal ownership, misaligned labels, regression suite ownership, budget deadlines, and design reviews, but nothing about table tennis. Could you clarify what you mean by "table tennis tournament"? Are you referring to a specific event, team, or competition? I could not find any information about a table tennis tournament in the company's records. The search results only show mentions of chess evenings and field tablets, but nothing related to table tennis. Could you provide more details about the tournament you're asking about? For example, who organized it, when it took place, or what it was about?"

## Right values without their source

These count as wrong.

None.

## Failed runs

- private fact, member: Which office is going to close? The answer was not ready after 120 seconds. Try again, or ask a narrower question.
