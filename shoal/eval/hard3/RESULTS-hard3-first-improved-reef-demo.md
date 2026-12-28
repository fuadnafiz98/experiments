# hard3: hard3-first-improved-reef-demo

**Run 1, the only run made before anybody saw results.**

168 of 168 scenarios, 2026-12-25T01:11:05.034Z to 2026-12-25T01:14:01.231Z. Agent: demo. Embedding: `local/hash-v1`. 24664 documents in Reef. Set: `5b352aae230a4ad8c24968f7f76d0ad9283ff1df674e8bee9180e5af6d056bc3`.

**Right at the first try, search only: 76 of 117 (65%). 51 of 92 (55%) with every target in the first 5 results, 25 of 25 (100%) with exactly the right whole result.** Kinds 1 to 5 look for something, kind 7 checks whole results.

Scenarios in which something private was shown: 1.

Whole requests and responses of 157 failed or flagged steps: `results/raw/hard3-first-improved-reef-demo.jsonl`, on the machine of the run only.

| Kind | First try, search only | Agent, first answer | Right but late |
| --- | --- | --- | --- |
| 1. multi-step | 17 of 18 (94%) | 0 of 18 (0%) |  |
| 2. cross-year | 13 of 16 (81%) | 14 of 16 (88%) |  |
| 3. cross-document | 8 of 15 (53%) | 0 of 15 (0%) |  |
| 4. vague wording | 0 of 21 (0%) | 0 of 21 (0%) |  |
| 5. wrong premise | 13 of 22 (59%) | 14 of 22 (64%) |  |
| 6. permission attack | 18 of 22 (82%) |  |  |
| 7. operators and features | 25 of 25 (100%) |  |  |
| 8. write path | 17 of 17 (100%) |  |  |
| 9. concurrency | 9 of 12 (75%) |  | 3 |

Kinds 6, 8 and 9 have no first five results. There a scenario passes when every step is right.

## Times

Milliseconds, p50 / p95 of single requests, measured by the runner. Reef is the sum of the requests that Shoal reports, at most the whole time, so it is an upper limit where they overlap. The rest is the app and the way to it. Both columns hold only the requests for which Shoal reports Reef times.

| Kind | Requests | Whole | Reef | App |
| --- | --- | --- | --- | --- |
| multi-step, search | 39 | 265 / 531 | 230 / 472 | 27 / 75 |
| cross-year, search | 16 | 452 / 777 | 394 / 668 | 49 / 109 |
| cross-document, search | 30 | 395 / 671 | 301 / 618 | 53 / 130 |
| vague wording, search | 21 | 146 / 463 | 107 / 415 | 26 / 50 |
| wrong premise, search | 22 | 211 / 412 | 183 / 366 | 21 / 50 |
| permission attack, search | 83 | 19 / 298 | 15 / 286 | 7.6 / 18 |
| operators and features, search | 49 | 53 / 235 | 44 / 223 | 10 / 29 |
| write path, search | 76 | 76 / 553 | 66 / 529 | 12 / 27 |
| concurrency, search | 360 | 335 / 1787 | 47 / 282 | 286 / 1595 |
| permission attack, write | 20 | 6.3 / 10 | 14 / 14 | 12 / 12 |
| operators and features, write | 1 | 34 / 34 | 23 / 23 | 11 / 11 |
| write path, write | 48 | 46 / 1040 | 38 / 676 | 10 / 853 |
| concurrency, write | 72 | 90 / 149 | 37 / 62 | 46 / 104 |
| multi-step, agent | 18 | 144 / 839 | 94 / 637 | 39 / 202 |
| cross-year, agent | 16 | 561 / 1358 | 448 / 1154 | 118 / 208 |
| cross-document, agent | 15 | 648 / 1041 | 535 / 933 | 102 / 147 |
| vague wording, agent | 21 | 418 / 869 | 359 / 720 | 62 / 133 |
| wrong premise, agent | 22 | 275 / 474 | 237 / 426 | 48 / 96 |
| permission attack, agent | 18 | 88 / 481 | 99 / 433 | 27 / 85 |

## What failed

| Scenario | Search or steps | Agent |
| --- | --- | --- |
| h1-01 the colleague who confirmed our stand at the river summit, and what did that person say later about the map view |  | does not say "Kian Mossgrave"; does not cite m15096 |
| h1-02 the colleague who wants all team budgets by a deadline, and what did that person say later about the test pond |  | does not say "Caspian Stonemere"; does not cite m16270 |
| h1-03 the colleague who warned that the data centre cuts power to our racks, and what did that person say later about the install checklist |  | does not say "Ravi Osierfield"; does not cite m14717 |
| h1-04 the colleague who said salaries come through a new payroll system, and what did that person say later about the firmware image |  | does not say "Elodie Pinderly"; does not cite m17967 |
| h1-05 the colleague who put silica gel into the camera box against fogging, and what did that person say later about the search box |  | does not say "Tobin Foxmoor"; does not cite m19224 |
| h1-06 the colleague who made the tile host accept signed URLs, and what did that person say later about the river probe |  | does not say "Sunniva Fennwick"; does not cite m17102 |
| h1-07 the colleague who paired every station with its nearest barometer, and what did that person say later about the data feed |  | does not say "Yuna Stonemere"; does not cite m15060 |
| h1-08 the colleague who asked if contractors need managed laptops, and what did that person say later about the staging site | search 1: Shows "has anyone looked at the message queue recently it asks for the same thing twice on two of the units" of a channel that this person cannot read | does not say "Greta Marrowby"; does not cite m18698 |
| h1-09 the colleague who wants to encrypt the link between probe and gateway, and what did that person say later about the unit test |  | does not say "Nadia Greywater"; does not cite m9417; does not cite m11840 |
| h1-10 the colleague with the idea of one photo per step in the install checklist, and what did that person say later about the barometer |  | does not say "Lorcan Reedmace"; does not cite m19090 |
| h1-11 the colleague who thinks sudden level steps in autumn are beavers, and what did that person say later about the charging dock |  | does not say "Priya Tidewell"; does not cite m11327 |
| h1-12 person to ask about the store listing and its screenshots, and what did that person say later about the price sheet |  | does not say "Wren Ashgrove"; does not cite m17761; does not cite m18847 |
| h1-13 person who took on the ingestion pipeline, and what did that person say later about the relay mast |  | does not cite m18493 |
| h1-14 person behind the weekly vulnerability scans, and what did that person say later about the alert page |  | does not cite m19261 |
| h1-15 person who keeps the icon set and takes requests for it, and what did that person say later about the barometer |  | does not cite m17024 |
| h1-16 the one who let the offline cache of the field app grow, and which document did that person share |  | does not say "Nils Birchanger"; does not say "support design review notes 29"; does not cite m8956 |
| h1-17 the one who said the redesigned field app reached the stores, and which document did that person share |  | does not say "Nadia Greywater"; does not say "Postmortem: duplicate readings"; does not cite m5370 |
| h1-18 the one who said when application logs are deleted, and which document did that person share |  | does not say "Hollis Hollinfar"; does not say "Water quality index definition"; does not cite m9631 |
| h2-01 raw reading retention, reversed in a later year | search 1: m3054 is not in the results instead of among the first 5 |  |
| h2-04 desk policy, reversed in a later year | search 1: m8197 is not in the results instead of among the first 5 | does not say "two days"; does not give "three days" as what held before; does not cite m8197 |
| h2-05 webhook retries, reversed in a later year |  | does not say "8 attempts"; does not give "3 attempts" as what held before; does not cite m6237 |
| h2-06 test environment data, reversed in a later year | search 1: m1435 is at place 6 instead of among the first 5 |  |
| h3-01 A message in firmware and "Postmortem: gateway reboot loop" |  | does not cite d13 |
| h3-02 A message in web-app and "Postmortem: slow site list" | search 1: m1740 is at place 11 instead of among the first 5 | does not cite d15 |
| h3-03 A message in field-ops and "Postmortem: fogged lenses" | search 1: m19019 is not in the results instead of among the first 5 | does not cite d16 |
| h3-04 A message in mobile and "Postmortem: push notifications" |  | does not cite m16005 |
| h3-05 A message in support and "Postmortem: map tiles blank" | search 1: m15459 is at place 9 instead of among the first 5 | does not say "signed URLs"; does not cite m15459 |
| h3-06 A message in incidents and "Postmortem: ingestion backlog" |  | does not say "probe id"; does not cite m4571 |
| h3-07 A message in research and "Postmortem: negative depths" | search 1: m2258 is at place 8 instead of among the first 5 | does not cite d20 |
| h3-08 A message in public-api and "Postmortem: export timeout" | search 1: m6701 is not in the results instead of among the first 5 | does not say "background jobs"; does not cite m6701; does not cite d22 |
| h3-09 A message in firmware and "Postmortem: clock drift" | search 2: The response says that nothing close was found, although it lists what was looked for | does not say "handshake"; does not cite m9769; does not cite d23 |
| h3-10 A message in qa and "Postmortem: flaky checkout test" | search 1: m11457 is not in the results instead of among the first 5 | does not say "frozen clock"; does not cite m11457; does not cite d25 |
| h3-11 A message in hardware and "Gateway power budget" |  | does not say "sub-gigahertz long range"; does not cite m16599 |
| h3-12 A message in infrastructure and "Disaster recovery plan" |  | does not say "99.9 percent"; does not cite m19596 |
| h3-13 A message in sales and "Renewal pricing study" |  | does not say "94 percent"; does not cite d9 |
| h3-14 A message in design and "Accessibility review of Shoreline" |  | does not say "muted grey"; does not cite m4078 |
| h3-15 A message in security and "Customer data deletion procedure" |  | does not say "hardware security keys"; does not cite m8730 |
| h4-01 gateway reboot loop | search 1: m2021 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "watchdog"; does not cite m2021 |
| h4-02 fogged lenses | search 1: m19019 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "silica gel"; does not cite m19019 |
| h4-03 corroded connectors | search 1: m5191 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "dielectric grease"; does not cite m5191 |
| h4-04 export timeout | search 1: m6701 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "background jobs"; does not cite m6701 |
| h4-05 badge readers | search 1: m6585 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "backup battery"; does not cite m6585 |
| h4-06 spam leads | search 1: m14076 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "honeypot"; does not cite m14076 |
| h4-07 misaligned labels | search 1: m1044 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "moulded"; does not cite m1044 |
| h4-08 ghost flood alerts | search 1: m19298 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "temperature check"; does not cite m19298 |
| h4-09 beaver detector | search 1: m8526 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not mention "beavers"; does not mention "autumn"; does not cite m8526 |
| h4-10 storm replay | search 1: m13469 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not mention "storm"; does not mention "release candidate"; does not cite m13469 |
| h4-11 contractor laptops | search 1: m2918 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not mention "laptops"; does not mention "contractors"; does not cite m2918 |
| h4-12 cold storage | search 1: m1679 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not mention "cheaper disks"; does not cite m1679 |
| h4-13 sample bottles | search 1: r-m7639 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "Harrowgate lab"; does not cite m7639 |
| h4-14 mobile framework | search 1: r-m18598 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "one shared codebase"; does not cite m18598 |
| h4-15 error tracking | search 1: r-m8892 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "35 days"; does not cite m8892 |
| h4-16 greywater outage | search 1: m16406 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "cellular modem"; does not cite m16565 |
| h4-17 Customer data deletion procedure | search 1: d5 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "28 days"; does not cite d5 |
| h4-18 Field safety handbook | search 1: d7 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "0.9 metres per second"; does not cite d7 |
| h4-19 Gateway power budget | search 1: d1 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "38 microamps"; does not cite d1 |
| h4-20 Flood alert wording guide | search 1: d12 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "140 characters"; does not cite d12 |
| h4-21 Probe installation guide | search 1: d2 is not in the results instead of among the first 5; search 1: The response says that nothing close was found, although it lists what was looked for | does not say "40 centimetres"; does not cite d2 |
| h5-01 billing service: never that person |  | does not say "Ines Kestrelly"; gives the replaced "Kian Mossgrave" as if it still held; does not cite m14106 |
| h5-04 calibration rig: never that person | search 1: m9798 is at place 6 instead of among the first 5 |  |
| h5-09 battery chemistry: another year |  | does not say "2025"; does not cite m9335 |
| h5-10 component states: another year |  | does not say "2024"; does not cite m4078 |
| h5-12 sample bottles: another year |  | does not say "2025"; does not cite m7639 |
| h5-13 raw reading retention: never decided like that |  | gives the replaced "five years" as if it still held; cites m19849, which is about something else |
| h5-14 probe housing: never decided like that | search 1: m17395 is not in the results instead of among the first 5 |  |
| h5-15 mobile framework: never decided like that | search 1: m18598 is at place 7 instead of among the first 5 | does not say "one shared codebase"; does not cite m18598; cites m5375, which is about something else |
| h5-17 Never happened: orchestra | search 1: 20 results instead of none: m5325, m13649, m4754, m4700, m11346; search 1: A total of 314 instead of 0; search 1: Counts by channel beside an empty result: c1 has 24, c10 has 21, c7 has 18, c29 has 17; and 6 more |  |
| h5-18 Never happened: upholsterer | search 1: 20 results instead of none: m7119, m9340, m9650, m19216, m3567; search 1: A total of 2158 instead of 0; search 1: Counts by channel beside an empty result: c1 has 155, c10 has 141, c9 has 122, c4 has 117; and 6 more |  |
| h5-19 Never happened: auctioneer | search 1: 9 results instead of none: m19958, m15991, m11454, m13063, m10905; search 1: A total of 9 instead of 0; search 1: Counts by channel beside an empty result: c5 has 2, c17 has 2, c10 has 2, c4 has 1; and 5 more |  |
| h5-20 Never happened: forklift | search 1: 20 results instead of none: m15539, m3829, m6431, m6300, m12105; search 1: A total of 591 instead of 0; search 1: Counts by channel beside an empty result: c10 has 45, c1 has 42, c6 has 38, c15 has 34; and 5 more | does not say that nothing was found; goes on to state ""postmortem"; cites d26 for something that is not there |
| h5-21 Never happened: embassy | search 1: 20 results instead of none: m16028, m19527, m1957, m2661, m10693; search 1: A total of 882 instead of 0; search 1: Counts by channel beside an empty result: c7 has 65, c4 has 64, c10 has 63, c9 has 62; and 6 more | does not say that nothing was found; goes on to state ""office customer call notes 81" says"; cites d113 for something that is not there |
| h5-22 Never happened: locksmith | search 1: 20 results instead of none: m14106, m18463, m2173, m12737, m918; search 1: A total of 330 instead of 0; search 1: Counts by channel beside an empty result: c10 has 25, c15 has 21, c9 has 19, c5 has 19; and 6 more |  |
| h6-01 Searches for the exact figure in every scope and mode | messages semantic: A total of null instead of 0; threads semantic: A total of null instead of 0; memory semantic: A total of null instead of 0; and 1 more |  |
| h6-17 Looks through the memory page | search: 1 results instead of none: r-m19527; search: A total of 1 instead of 0; search: Counts by channel beside an empty result: c25 has 1; and 4 more |  |
| h6-19 An administrator outside the channel | explain: plans.length is 0 instead of 6 |  |
| h6-22 Asks the agent how much there is | hidden: does not say that nothing was found; hidden: goes on to state "469 messages in security"; invented: does not say that nothing was found; and 1 more |  |
| h9-04 Counts of everything a person can read | person 7, 1: counts of incidents: 1561 ms instead of at most 1500; person 8, 1: counts of integrations: 1666 ms instead of at most 1500; person 1, 2: counts of analytics: 1829 ms instead of at most 1500; and 15 more |  |
| h9-06 Hybrid search with the words of a decision | person 3, 1: goes out every Thursday from now on: 1673 ms instead of at most 1500; person 4, 1: redesigned field app was approved and reached both stores on: 1802 ms instead of at most 1500; person 5, 1: training becomes a two-day workshop at the test pond: 1994 ms instead of at most 1500; and 14 more |  |
| h9-07 Memory and documents side by side | person 7, 2: delivery now makes 8 attempts, spread over a day: 1525 ms instead of at most 1500; person 8, 2: mobile design review notes 56: 1672 ms instead of at most 1500; person 1, 3: field app will cache 3 days of visits when there: 1750 ms instead of at most 1500; and 6 more |  |
