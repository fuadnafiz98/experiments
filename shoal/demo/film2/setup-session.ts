import type { Command } from "./shell";

/** Describes a scene in the terminal: what somebody types, and what the output has to show. */
export interface TerminalScene {
  id: string; chapter: number; title: string; caption: string;
  rule: string;
  shows: string[];
  found: string;
  commands: Command[];
  most?: number;
}

export const reefTerminal = "Terminal 1, Reef", mainTerminal = "Terminal 2", webTerminal = "Terminal 3, web app", secondReefTerminal = "Terminal 4, second Reef";

const here = (...texts: string[]): Command[] => texts.map(text => ({ terminal: mainTerminal, text }));

const three = (query: string, where = "") => `for i in 1 2 3; do ${where}query shoal-messages-2026 '${query}'; done`;
const misspelt = '{"filters": ["text", "Fuzzy", "barometr", {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}], "aggregate_by": {"messages": ["Count"]}}';

/** Lists the terminal scenes in the order in which they are run. Every command is the one that a person would type. */
export const terminalScenes: TerminalScene[] = [
  {
    id: "install-reef", chapter: 1, title: "Install Reef", caption: "Reef is a Python program. It needs a virtual environment and its requirements, nothing else.",
    rule: "both commands end without an error", shows: ["Successfully installed"], found: "Reef's requirements are installed, with those for its tests.", most: 3_500,
    commands: here("python3.12 -m venv .venv", ".venv/bin/python -m pip install -r requirements-dev.txt"),
  },
  {
    id: "install-shoal", chapter: 1, title: "Install Shoal", caption: "Shoal is a Next.js app. Its example settings are enough for the demo and need no key of a model provider.",
    rule: "npm installs the packages, and the settings name the address of Reef", shows: ["added \\d+ packages", "REEF_URL="], found: "Installed. The settings file names Reef and has no model key.", most: 3_000,
    commands: here("cd ../shoal", "npm ci", "cp .env.example apps/web/.env.local", "cat apps/web/.env.local"),
  },
  {
    id: "start-reef", chapter: 1, title: "Start Reef", caption: "Reef runs in a terminal of its own and keeps everything in one SQLite file. The second terminal asks whether it is well.",
    rule: "Reef says that it runs, and answers ok", shows: ["Uvicorn running", '"status":"ok"'], found: "Reef listens on port 8787 and is healthy.",
    commands: [{ terminal: reefTerminal, text: "npm run reef", until: "Uvicorn running[^\\n]*\\n" }, ...here("curl -i http://127.0.0.1:8787/healthz")],
  },
  {
    id: "generate-and-index", chapter: 1, title: "Make the company and index it", caption: "One command writes a company that does not exist, then sends every message, thread, record and document to Reef.",
    rule: "all six namespaces are done", shows: ["messages: \\d+", "shoal-documents: done", "\\d+ documents in"], found: "The counts and times are what the command printed.", most: 9_000,
    commands: here("npm run setup"),
  },
  {
    id: "build", chapter: 1, title: "Build and start the web app", caption: "The production build, then the server in a third terminal. After this the app answers in the browser.",
    rule: "the build ends without an error, and the sign-in page answers with 200", shows: ["Compiled successfully", "Ready", "200"], found: "Shoal runs on port 3000, on top of Reef.", most: 5_000,
    commands: [...here("npm run build"), { terminal: webTerminal, text: "npm start", until: "Ready in[^\\n]*\\n" }, ...here("curl -s -o /dev/null -w '%{http_code}\\n' http://127.0.0.1:3000/sign-in")],
  },
  {
    id: "namespaces", chapter: 2, title: "Namespaces and document counts", caption: "The messages have one namespace for each year. Metadata tells how many documents each has and whether its index is ready.",
    rule: "all six namespaces are up to date", shows: ["shoal-messages-2026 +\\d+ +up-to-date", "shoal-threads +\\d+ +up-to-date"], found: "Six namespaces, every index is up to date.",
    commands: here("export REEF=http://127.0.0.1:8787 REEF_API_KEY=local-development-key", 'get() { curl -s "$REEF$1" -H "Authorization: Bearer $REEF_API_KEY"; }',
      `for name in $(get /v1/namespaces | jq -r '.namespaces[].id'); do\n  printf '%-22s %6s  %s\\n' $name $(get /v2/namespaces/$name/metadata | jq -r '.approx_row_count, .index.status')\ndone`),
  },
  {
    id: "schema", chapter: 2, title: "The schema", caption: "The text of a message has a vector, words for BM25, and the options regex, glob and fuzzy, which build the new trigram index.",
    rule: "the text has all three options", shows: ['"regex": true', '"glob": true', '"fuzzy": true', '"channel_id":"string"'], found: "The other attributes can be filtered, from channel to reactions.",
    commands: here("get /v2/namespaces/shoal-messages-2026/metadata | jq '.schema.text | {type, embed, regex, glob, fuzzy, language: .full_text_search.language}'",
      "get /v2/namespaces/shoal-messages-2026/metadata | jq -c '.schema | with_entries(select(.value.filterable) | .value |= .type)'"),
  },
  {
    id: "index-check", chapter: 2, title: "Is the index right?", caption: "Reef can compare every index with its documents while the server runs. The table shows the format of each index.",
    rule: "there is no problem, and every index has format 9", shows: ["6 namespaces checked, 0 problems", "shoal-messages-2026 +format 9 "], found: "Nothing is wrong, and all have attribute index format 9.",
    commands: here("cd ../reef && .venv/bin/python -m reef.index check --db ../shoal/data/reef.sqlite3",
      `.venv/bin/python -m sqlite3 ../shoal/data/reef.sqlite3 "SELECT printf('%-22s format %d  %6d documents', name, version, docs) FROM index_meta" | tr -d "(),'"`),
  },
  {
    id: "second-reef", chapter: 4, title: "A second Reef without the trigram index", caption: "For a comparison, a backup of the same data runs on another port with the two trigram paths switched off.",
    rule: "the second Reef runs", shows: ["Uvicorn running on [^\\n]*8790"], found: "Same documents, same code. Only the two read paths are off.",
    commands: [...here("REEF_DB=../shoal/data/reef.sqlite3 .venv/bin/python -m reef.backup --output ../shoal/data/second.sqlite3"),
      { terminal: secondReefTerminal, text: "REEF_DB=data/second.sqlite3 REEF_URL=http://127.0.0.1:8790 REEF_DISABLE_PATHS=pattern-grams,fuzzy-grams npm run reef", until: "Uvicorn running[^\\n]*\\n" }],
  },
  {
    id: "fuzzy", chapter: 4, title: "A misspelt word, with and without trigrams", caption: "Counts the messages with a word that is at most one letter away from barometr. First Reef as it is, then the second Reef.",
    rule: "both count the same, the first from the index and the second by reading every document", shows: ['"plan":"candidates"', '"plan":"scan"'], found: "The same count. The plan candidates comes from the trigrams, scan reads every message.",
    commands: here(`query() {\n  curl -s "$REEF/v2/namespaces/$1/query" -H "Authorization: Bearer $REEF_API_KEY" --json "$2" -w '"%header{x-reef-plan}"' |\n    jq -cs '{answer: (.[0].aggregations // (.[0].rows | map(.text))), ms: .[0].performance.server_total_ms, plan: .[1]}'\n}`,
      three(misspelt), three(misspelt, "REEF=http://127.0.0.1:8790 ")),
  },
  {
    id: "attribute-index", chapter: 4, title: "A range of strings and the beginning of a name", caption: "Strings can now be compared in the index. A glob that begins with letters reads only the values that begin with them.",
    rule: "neither query reads every document", shows: ['"spring":\\d+[^\\n]*"plan":"count-index"', '"messages":\\d+[^\\n]*"plan":"candidates"'], found: "Spring by a string range over months, then all channels that begin with field.",
    commands: here(`query shoal-messages-2026 '{"filters": ["And", [["month", "Gte", "2026-03"], ["month", "Lt", "2026-06"]]], "aggregate_by": {"spring": ["Count"]}}'`,
      `query shoal-messages-2026 '{"filters": ["channel_name", "Glob", "field*"], "aggregate_by": {"messages": ["Count"]}}'`),
  },
  {
    id: "empty-arrays", chapter: 4, title: "Empty lists stay empty lists", caption: "Four notes: two with an empty list of tags, one without tags, one with a tag. An empty list used to be lost, now it can be counted.",
    rule: "two notes have an empty list and one has none", shows: ['"empty":2', '"missing":1'], found: "Two empty lists and one missing value, told apart. Four notes are few enough to read them all.",
    commands: here(`curl -s "$REEF/v2/namespaces/tide-notes" -H "Authorization: Bearer $REEF_API_KEY" --json '{"upsert_rows": [\n  {"id": 1, "tags": []}, {"id": 2, "tags": []}, {"id": 3}, {"id": 4, "tags": ["harbour"]}]}' | jq -c '{status, rows_affected}'`,
      `query tide-notes '{"filters": ["tags", "Eq", []], "aggregate_by": {"empty": ["Count"]}}'`, `query tide-notes '{"filters": ["tags", "Eq", null], "aggregate_by": {"missing": ["Count"]}}'`),
  },
  {
    id: "delete-missing", chapter: 4, title: "Deleting what is not there", caption: "The first request deletes the notes. The second finds no such namespace and says so, as turbopuffer documents it.",
    rule: "the first answer is 200 and the second 404", shows: ["OK[^\\n]*200", "was not found[^\\n]*404"], found: "200 for the namespace that was there, 404 for the one that is gone.",
    commands: here(`for i in 1 2; do curl -s -X DELETE "$REEF/v2/namespaces/tide-notes" -H "Authorization: Bearer $REEF_API_KEY" -w '  %{http_code}\\n'; done`),
  },
  {
    id: "filtered-vectors", chapter: 4, title: "Nearest messages in one small channel", caption: "A filter that keeps few documents makes the search exact: Reef compares every message that passes. The vectors here count words.",
    rule: "the search answers with exact vector ranking", shows: ['"plan":"(vector-exact|candidates)"'], found: "All messages of the channel were compared, so the order is exact.",
    commands: here(`query shoal-messages-2026 '{"rank_by": ["text", "ANN", ["Embed", "cameras at the weir in the cold"]], "filters": ["channel_name", "Eq", "field-ops"], "limit": 3, "include_attributes": ["text"]}'`,
      `query shoal-messages-2026 '{"filters": ["channel_name", "Eq", "field-ops"], "aggregate_by": {"candidates": ["Count"]}}'`),
  },
  {
    id: "reef-tests", chapter: 5, title: "One test file of Reef", caption: "Among other things these tests compare answers from the trigram index with answers that read all documents.",
    rule: "every test passes", shows: ["\\d+ passed"], found: "The trigram tests pass. The whole suite takes much longer and is on the last card.", most: 3_000,
    commands: here(".venv/bin/python -m pytest -q tests/test_r3b_grams.py"),
  },
  {
    id: "compatibility", chapter: 5, title: "Compatibility cases", caption: "Recorded requests with the answers that turbopuffer's public documentation describes, each on an empty Reef of its own.",
    rule: "every case answers as recorded", shows: ["\\d+ cases, 0 not as recorded"], found: "Every case answers as recorded.", most: 1_500,
    commands: here(".venv/bin/python -m compatibility.runner"),
  },
  {
    id: "shoal-tests", chapter: 5, title: "Shoal's tests", caption: "Some of them start a Reef of their own and check who may read what. SHOAL_REQUIRE_REEF makes them fail if there is none.",
    rule: "no test fails", shows: ["pass \\d+", "fail 0"], found: "No failure. One test is skipped, because it needs a private file.", most: 7_000,
    commands: here("cd ../shoal && SHOAL_REQUIRE_REEF=1 npm test"),
  },
];
