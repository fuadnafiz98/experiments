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

export const reefTerminal = "Terminal 1, Reef", mainTerminal = "Terminal 2", webTerminal = "Terminal 3, web app", previousTerminal = "Terminal 4, Reef before", currentTerminal = "Terminal 5, Reef now";

const here = (...texts: string[]): Command[] => texts.map(text => ({ terminal: mainTerminal, text }));

/** The last commit before the changes that the film shows first. */
export const previousRevision = "6b3ad2e";

const serve = "-m uvicorn reef.api:create_app --factory --no-access-log";

const both = (address: string, body: string, shown: string) => `both ${address} '${body}' '${shown}'`;

/** Lists the terminal scenes in the order in which they are run. Every command is the one that a person would type. */
export const terminalScenes: TerminalScene[] = [
  {
    id: "install-reef", chapter: 3, title: "Install Reef", caption: "Reef is a Python program. It needs a virtual environment and its requirements, nothing else.",
    rule: "both commands end without an error", shows: ["Successfully installed"], found: "Reef's requirements are installed, with those for its tests.", most: 3_500,
    commands: here("python3.12 -m venv .venv", ".venv/bin/python -m pip install -r requirements-dev.txt"),
  },
  {
    id: "two-reefs", chapter: 2, title: "Reef before and Reef now, with models of this machine", caption: "The version before these changes and the current one run side by side. Both use an embedding and a reranking model on this machine.",
    rule: "both run", shows: ["Uvicorn running on [^\\n]*8791", "Uvicorn running on [^\\n]*8790"], found: "Port 8791 is Reef before, 8790 is Reef now. Each has a database of its own.",
    commands: [...here(`cat > ../models.env <<'END'
REEF_API_KEY=local-development-key
REEF_EMBED_URL=http://embed:8080/v1/embeddings
REEF_EMBED_MODEL=qwen3-embedding-0.6b
REEF_EMBED_DIMS=1024
REEF_RERANK_URL=http://rerank:8080/v1/rerank
REEF_RERANK_MODEL=qwen3-reranker-0.6b
OPENBLAS_NUM_THREADS=1
END`),
      { terminal: previousTerminal, text: `cd ../before/reef && set -a && . ../../models.env && REEF_DB=before.sqlite3 ../../reef/.venv/bin/python ${serve} --port 8791`, until: "Uvicorn running[^\\n]*\\n" },
      { terminal: currentTerminal, text: `cd ../reef && set -a && . ../models.env && REEF_DB=now.sqlite3 .venv/bin/python ${serve} --port 8790`, until: "Uvicorn running[^\\n]*\\n" }],
  },
  {
    id: "new-long-text", chapter: 2, title: "Texts too long for the model", caption: "A log with 30,000 random letters is more than the embedding model reads. It used to refuse the whole write, now Reef cuts the text for the model.",
    rule: "the write failed before, works now, and the text is then found by its meaning", shows: ["before[^\\n]*error", 'now[^\\n]*"rows_upserted":2', 'now[^\\n]*"first":1'], found: "The whole text is stored. Only the model reads a shorter one.",
    commands: here(`both() {
  for port in 8791 8790; do
    [ $port = 8791 ] && printf 'before  ' || printf 'now     '
    curl -s "http://127.0.0.1:$port/$1" -H "Authorization: Bearer local-development-key" --json "$2" | jq -c "if .error then {error: .error[:90]} else $3 end"
  done
}`,
      `log="The dam gate opens at 14 bar. $(head -c 22500 /dev/urandom | base64 -w0)"`,
      `both v2/namespaces/logs '{"schema": {"text": {"type": "string", "filterable": false, "embed": {"model": "qwen3-embedding-0.6b"}}},
  "upsert_rows": [{"id": 1, "text": "'"$log"'"}, {"id": 2, "text": "Lunch is at noon."}]}' '{rows_upserted}'`,
      both("v2/namespaces/logs/query", '{"rank_by": ["text", "ANN", ["Embed", "pressure for the sluice"]], "limit": 1}', "{first: .rows[0].id}")),
  },
  {
    id: "new-order", chapter: 2, title: "A query without rank_by", caption: "The quickstart of turbopuffer and LangChain send a query with nothing but a limit. Reef refused it, now it returns rows in the order of their ids.",
    rule: "it was refused before and gives both rows now", shows: ["before[^\\n]*rank_by", 'now[^\\n]*"ids":\\[1,2\\]'], found: "The first script that a new user copies from the documentation now works.",
    commands: here(`both v2/namespaces/bikes '{"schema": {"text": {"type": "string", "full_text_search": {"language": "dutch", "stemming": true}}},
  "upsert_rows": [{"id": 2, "text": "Twee fietsen"}, {"id": 1, "text": "Drie oude huizen"}]}' '{rows_upserted}'`,
      both("v2/namespaces/bikes/query", '{"limit": 2}', "{ids: [.rows[].id]}")),
  },
  {
    id: "new-languages", chapter: 2, title: "Dutch word forms and parts of Chinese words", caption: "Fiets now finds fietsen. In Chinese, a part of a longer word is found too: here university in the name of Peking University.",
    rule: "both searches found nothing before and find the text now", shows: ['before +\\{"found":\\[\\]\\}[^]*now[^\\n]*Twee fietsen', 'now[^\\n]*北京大学'], found: "Both were missed before. Text indexes of these languages are rebuilt once after an update.",
    commands: here(both("v2/namespaces/bikes/query", '{"rank_by": ["text", "BM25", "fiets"], "limit": 2, "include_attributes": ["text"]}', "{found: [.rows[].text]}"),
      `both v2/namespaces/chinese '{"schema": {"text": {"type": "string", "full_text_search": {"tokenizer": "smartcn"}}},
  "upsert_rows": [{"id": 1, "text": "我在北京大学学习计算机科学"}]}' '{rows_upserted}'`,
      both("v2/namespaces/chinese/query", '{"rank_by": ["text", "BM25", "大学"], "limit": 2, "include_attributes": ["text"]}', "{found: [.rows[].text]}")),
  },
  {
    id: "new-recall", chapter: 2, title: "Recall on any vector column", caption: "Recall tells how many of the true nearest vectors a search returns. It used to need a column that is called vector.",
    rule: "it was refused before and gives a recall now", shows: ["before[^\\n]*No vectors", 'now[^\\n]*"avg_recall":[01]'], found: "500 pictures with 16 numbers each. 1 means that every true neighbour was found.",
    commands: here(`both v2/namespaces/pictures "$(jq -nc '{distance_metric: "cosine_distance", schema: {picture: {type: "[16]f32", ann: true}},
  upsert_rows: [range(500) | . as $id | {id: $id, picture: [range(16) | ($id * 37 + . * 101) % 97 + 1]}]}')" '{rows_upserted}'`,
      both("v1/namespaces/pictures/_debug/recall", '{"num": 5, "top_k": 10}', "{avg_recall}")),
  },
  {
    id: "new-phrases", chapter: 2, title: "Phrases in 40,000 documents", caption: "The newest messages with a phrase, three times each. Reef used to read every document for that and now takes the places of the words from the index.",
    rule: "both give the same rows, and the times are those that Reef reports", shows: ['before +\\{"ids":(\\[[^\\]]+\\])[^\\n]*"ms":\\d+[^]*now +\\{"ids":\\1[^\\n]*"ms":\\d+'], found: "The same rows from both.",
    commands: here(`jq -nc '{schema: {text: {type: "string", full_text_search: true}}, upsert_rows: [range(40000) | {id: ., time: ((. * 7919) % 40000),
  text: "Report \\(.) from the \\(["harbour","weir","bridge","mill"][. % 4]): the \\(["solar panel","panel, solar"][. % 3 % 2]) works and the water level is \\(. % 90)"}]}' > rows.json`,
      "both v2/namespaces/reports @rows.json '{rows_upserted}'",
      `for i in 1 2 3; do ${both("v2/namespaces/reports/query", '{"rank_by": ["time", "desc"], "filters": ["text", "ContainsTokenSequence", "solar panel"], "limit": 5}', "{ids: [.rows[].id], ms: .performance.server_total_ms}")}; done`),
  },
  {
    id: "install-shoal", chapter: 3, title: "Install Shoal", caption: "Shoal is a Next.js app. Its example settings are enough for the demo and need no key of a model provider.",
    rule: "npm installs the packages, and the settings name the address of Reef", shows: ["added \\d+ packages", "REEF_URL="], found: "Installed. The settings file names Reef and has no model key.", most: 3_000,
    commands: here("cd ../shoal", "npm ci", "cp .env.example apps/web/.env.local", "cat apps/web/.env.local"),
  },
  {
    id: "start-reef", chapter: 3, title: "Start Reef", caption: "Reef runs in a terminal of its own and keeps everything in one SQLite file. The second terminal asks whether it is well.",
    rule: "Reef says that it runs, and answers ok", shows: ["Uvicorn running", '"status":"ok"'], found: "Reef listens on port 8787 and is healthy.",
    commands: [{ terminal: reefTerminal, text: "npm run reef", until: "Uvicorn running[^\\n]*\\n" }, ...here("curl -i http://127.0.0.1:8787/healthz")],
  },
  {
    id: "generate-and-index", chapter: 3, title: "Make the company and index it", caption: "One command writes a company that does not exist, then sends every message, thread, record and document to Reef.",
    rule: "all six namespaces are done", shows: ["messages: \\d+", "shoal-documents: done", "\\d+ documents in"], found: "The counts and times are what the command printed.", most: 9_000,
    commands: here("npm run setup"),
  },
  {
    id: "build", chapter: 3, title: "Build and start the web app", caption: "The production build, then the server in a third terminal. After this the app answers in the browser.",
    rule: "the build ends without an error, and the sign-in page answers with 200", shows: ["Compiled successfully", "Ready", "200"], found: "Shoal runs on port 3000, on top of Reef.", most: 5_000,
    commands: [...here("npm run build"), { terminal: webTerminal, text: "npm start", until: "Ready in[^\\n]*\\n" }, ...here("curl -s -o /dev/null -w '%{http_code}\\n' http://127.0.0.1:3000/sign-in")],
  },
  {
    id: "namespaces", chapter: 4, title: "Namespaces and document counts", caption: "The messages have one namespace for each year. Metadata tells how many documents each has and whether its index is ready.",
    rule: "all six namespaces are up to date", shows: ["shoal-messages-2026 +\\d+ +up-to-date", "shoal-threads +\\d+ +up-to-date"], found: "Six namespaces, every index is up to date.",
    commands: here("export REEF=http://127.0.0.1:8787 REEF_API_KEY=local-development-key", 'get() { curl -s "$REEF$1" -H "Authorization: Bearer $REEF_API_KEY"; }',
      `for name in $(get /v1/namespaces | jq -r '.namespaces[].id'); do\n  printf '%-22s %6s  %s\\n' $name $(get /v2/namespaces/$name/metadata | jq -r '.approx_row_count, .index.status')\ndone`),
  },
  {
    id: "schema", chapter: 4, title: "The schema", caption: "The text of a message has a vector, words for BM25, and the options regex, glob and fuzzy, which build a trigram index.",
    rule: "the text has all three options", shows: ['"regex": true', '"glob": true', '"fuzzy": true', '"channel_id":"string"'], found: "The other attributes can be filtered, from channel to reactions.",
    commands: here("get /v2/namespaces/shoal-messages-2026/metadata | jq '.schema.text | {type, embed, regex, glob, fuzzy, language: .full_text_search.language}'",
      "get /v2/namespaces/shoal-messages-2026/metadata | jq -c '.schema | with_entries(select(.value.filterable) | .value |= .type)'"),
  },
  {
    id: "index-check", chapter: 4, title: "Is the index right?", caption: "Reef can compare every index with its documents while the server runs. The table shows the format of each index.",
    rule: "there is no problem, and every index has format 9", shows: ["6 namespaces checked, 0 problems", "shoal-messages-2026 +format 9 "], found: "Nothing is wrong, and all have attribute index format 9.",
    commands: here("cd ../reef && .venv/bin/python -m reef.index check --db ../shoal/data/reef.sqlite3",
      `.venv/bin/python -m sqlite3 ../shoal/data/reef.sqlite3 "SELECT printf('%-22s format %d  %6d documents', name, version, docs) FROM index_meta" | tr -d "(),'"`),
  },
  {
    id: "reef-tests", chapter: 6, title: "One test file of Reef", caption: "Among other things these tests compare answers from the trigram index with answers that read all documents.",
    rule: "every test passes", shows: ["\\d+ passed"], found: "The trigram tests pass. The whole suite takes much longer and is on the last card.", most: 3_000,
    commands: here(".venv/bin/python -m pytest -q tests/test_r3b_grams.py"),
  },
  {
    id: "compatibility", chapter: 6, title: "Compatibility cases", caption: "Recorded requests with the answers that turbopuffer's public documentation describes, each on an empty Reef of its own.",
    rule: "every case answers as recorded", shows: ["\\d+ cases, 0 not as recorded"], found: "Every case answers as recorded.", most: 1_500,
    commands: here(".venv/bin/python -m compatibility.runner"),
  },
  {
    id: "shoal-tests", chapter: 6, title: "Shoal's tests", caption: "Some of them start a Reef of their own and check who may read what. SHOAL_REQUIRE_REEF makes them fail if there is none.",
    rule: "no test fails", shows: ["pass \\d+", "fail 0"], found: "No failure. One test is skipped, because it needs a private file.", most: 7_000,
    commands: here("cd ../shoal && SHOAL_REQUIRE_REEF=1 npm test"),
  },
];
