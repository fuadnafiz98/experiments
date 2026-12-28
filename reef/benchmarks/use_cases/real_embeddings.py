"""Search quality, recall and latency of Reef on real text with real embeddings.

    python -m benchmarks.use_cases.real_embeddings corpus --work DIR --pages PAGES --repository REPO
    python -m benchmarks.use_cases.real_embeddings embed --work DIR --key-file KEY --budget 0.05
    python -m benchmarks.use_cases.real_embeddings pool --work DIR
    python -m benchmarks.use_cases.real_embeddings search --work DIR
    python -m benchmarks.use_cases.real_embeddings scan --work DIR
    python -m benchmarks.use_cases.real_embeddings words --work DIR
    python -m benchmarks.use_cases.real_embeddings hook --work DIR --key-file KEY
    python -m benchmarks.use_cases.real_embeddings grow --work DIR
    python -m benchmarks.use_cases.real_embeddings large --work DIR --server-env REEF_ANN_EXACT_BELOW=0
    python -m benchmarks.use_cases.real_embeddings rerank --work DIR --rerank-url URL --rerank-model NAME

PAGES holds the Markdown pages of the turbopuffer documentation (listed in https://turbopuffer.com/llms.txt),
one file each, with `/` in the address written as `_`. REPO is the folder of Reef whose Markdown files are
added. `embed` sends the text to OpenRouter once and keeps the vectors in DIR. `search` and `large` need no
key. `hook` pays for its few texts at every run. The key can also be in OPENROUTER_API_KEY; it is never printed.

--embed-url names another OpenAI-compatible server, up to `/v1`, such as a local `llama-server`. It is asked
without a key, a budget or a usage check. Give --model and --dims with it, in every phase, and --query-prefix
if the model wants an instruction before a question. Vectors of several models can share DIR.
`rerank` compares rankings with and without a Cohere-style reranking server; --rerank-url is its full address.

The questions and their answers are in QUESTIONS. An answer is a document and a phrase of the passage that
answers the question, so the labels survive a different cut of the text. `pool` prints the passages that the
three rankings find and that have no label yet, for a person or a model to read.
"""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path

import httpx
import numpy as np
import turbopuffer

from benchmarks.harness import Server

OPENROUTER = "https://openrouter.ai/api/v1"
MODEL = "openai/text-embedding-3-small"
DIMS = 1536
TARGET_CHARACTERS = 1000
QUESTIONS = [
    (
        "how do i make the search ignore typos",
        [
            ("docs_filtering", "Use patterns with longer"),
            ("docs_filtering", "Will match substrings within"),
            ("docs_filtering", "Trigram index + post-filter"),
            ("docs_fts", "You can use fuzzy"),
            ("docs_fts", "true, }, }, ) result"),
            ("docs_fts", "FuzzyParams, RankBy, RankByText, Row,"),
            ("docs_fts", "Queries of 6 or"),
            ("docs_fts", "6, distance: 1 }],"),
            ("docs_fts", "This query ranks values"),
            ("docs_schema", "Builds a trigram index that"),
        ],
    ),
    (
        "whats the max size of a single document",
        [("docs_limits", "Max attribute names per"), ("COMPATIBILITY.md", "Max 256 auto-embedded rows")],
    ),
    (
        "can i search by meaning and by keywords at the same time",
        [
            ("docs_concepts", "Hybrid search combines multiple"),
            ("docs_fts", "Use full-text search when"),
            ("docs_hybrid", "To improve search quality,"),
            ("docs_hybrid", "The example below uses"),
        ],
    ),
    (
        "how to get only 5 results per category",
        [
            ("docs_query", "In a multi-query, each"),
            ("docs_query", "For example, to ensure"),
            ("docs_query", "docs per category Limit"),
            ("docs_query", "QueryLimitPer { public static"),
            ("docs_query", "docs per category limit={"),
            ("docs_query", "# No more than 5 docs per category limit: {"),
            ("docs_query", "0.1]], // No more"),
        ],
    ),
    (
        "delete everything that matches a filter",
        [
            ("docs_write", "It has the same"),
            ("docs_write", "To delete documents that"),
            ("docs_write", 'Guide for Beginners", "views": 10},'),
            ("docs_write", "rows that were deleted"),
            ("docs_write", "or less views res,"),
            ("docs_write", "1 var queryResult = ns.query("),
            ("docs_write", "print(result.rows_affected) # 1 results"),
            ("docs_write", "puts result.rows_affected # 1"),
            ("docs_write", "or less views let"),
            ("docs_write", "or less views const"),
        ],
    ),
    (
        "how much does it cost if i store lots of data but almost never query it",
        [("pricing", "All prices are in")],
    ),
    (
        "do i lose data if the machine crashes right after a write",
        [
            ("docs_architecture", "Each namespace has its"),
            ("docs_concepts", "Write operations for a"),
            ("docs_guarantees", "This document serves as"),
            ("COMPATIBILITY.md", "A storage error no"),
            ("README.md", "Reef finds the matching"),
            ("VERIFICATION.md", "Every acknowledged write must"),
            ("docs/PLAN-USE-CASES.md", "No data loss was"),
        ],
    ),
    (
        "why is my first query so slow",
        [
            ("docs_architecture", "API routes to a"),
            ("docs_architecture", "In reality, there are"),
            ("docs_concepts", "After a cold query,"),
            ("docs_guarantees", "This means there is"),
            ("docs_tradeoffs", "Since all data is"),
            ("README.md", "ANN compares every vector"),
        ],
    ),
    (
        "copy a namespace to another region for backups",
        [
            ("docs_backups", "with a 1GB namespace."),
            ("docs_backups", "Historically, customers have rebuilt"),
            ("docs_backups", "To maintain up-to-date backups,"),
            ("docs_export", "Duplicate a namespace in"),
            ("docs_write", "To copy all documents"),
        ],
    ),
    (
        "can i use my own encryption key per customer",
        [
            ("docs_byoc_configuration", "CMEK is not yet"),
            ("docs_encryption", "CMEK can often be"),
            ("docs_security", "KMS to encrypt their"),
            ("README.md", "AES keys. Use a"),
            ("README.md", "On the first write,"),
        ],
    ),
    (
        "whats the differnce between branching and copying a namespace",
        [("docs_branching", "when you need a"), ("docs_export", "Duplicate a namespace in")],
    ),
    (
        "how many dimensions can a vector have",
        [
            ("docs_limits", "Max vector columns per"),
            ("COMPATIBILITY.md", "Max 8 vector columns"),
            ("docs/API-MAP.md", "Max vector columns per"),
        ],
    ),
    (
        "what does f16 do for me, is it less accurate",
        [
            ("docs_byoc_embeddings", "The provider name is"),
            ("docs_performance", "Smaller vectors will be"),
            ("docs_roadmap", "query cost compared to"),
            ("pricing", "Each dimension uses 4"),
            ("docs/API-MAP.md", "About 430 to 660"),
        ],
    ),
    (
        "insert a row only if the id doesnt exist yet",
        [("docs_write", "ID already exists. Since"), ("docs_write", "to only apply writes")],
    ),
    (
        "only overwrite a document when the new version is newer",
        [
            ("docs_quickstart", "Only update a document"),
            ("docs_quickstart", "a newer timestamp var"),
            ("docs_quickstart", "), DistanceMetric = DistanceMetric.CosineDistance,"),
            ("docs_quickstart", "```python # Only update"),
            ("docs_quickstart", "a newer timestamp let"),
            ("docs_quickstart", "a newer timestamp const"),
            ("docs_write", "ID already exists. Since"),
            ("docs_write", "to only apply writes"),
            ("docs_write", "occurs. var writeResult = await"),
            ("docs_write", "regression occurs. res, err"),
            ("docs_write", "occurs. var writeResult = ns.write("),
            ("docs_write", "Guide for Beginners (final)',"),
            ("docs_write", "result = ns.write( upsert_rows:"),
            ("docs_write", "ExprRefNew, Filter, RankBy, RankByAttributeOrder,"),
            ("docs_write", "titles, making sure no"),
        ],
    ),
    (
        "make matches in the title count more than in the body",
        [
            ("docs_fts", "Stemming = false, RemoveStopwords"),
            ("docs_fts", "on `content`. result, err"),
            ("docs_fts", "`content`. var result = ns.query("),
            ("docs_fts", "} ) # Advanced"),
            ("docs_fts", "full_text_search: { # See"),
            ("docs_fts", "hits on `content`. let"),
            ("docs_fts", "To weight one field"),
            ("docs_query", "ANN and kNN queries"),
        ],
    ),
    (
        "search as you type, last word is not finished yet",
        [
            ("docs_filtering", "That filter matches documents"),
            ("docs_fts", "Prefix queries run directly"),
            ("docs_fts", "matches score 1.0). curl"),
            ("docs_fts", "var filtered = await"),
            ("docs_fts", "var ranked = await"),
            ("docs_fts", 'with "wal". filtered, err'),
            ("docs_fts", "FtsPrefix { public static"),
            ("docs_fts", "var ranked = ns.query("),
            ("docs_fts", "polar bear sleeps'}, ],"),
            ("docs_fts", "Filter, RankBy, RankByAttributeOrder, Row,"),
            ("docs_fts", "let ranked = ns"),
            ("docs_fts", "const filtered = await"),
        ],
    ),
    (
        "show the matching words highlighted in the results",
        [
            ("docs_fts", "Highlighting is in beta,"),
            ("docs_fts", "You choose the key"),
            ("docs_fts", "To get match positions"),
            ("docs_query", "Default 3, maximum 1024."),
        ],
    ),
    ("wich languages are supported for stemming", [("docs_fts", "French and Spanish, enable")]),
    (
        "how do i count documents per group",
        [
            ("docs_aggregations", "When aggregating, you can"),
            ("docs_aggregations", '1, "color": "blue" }'),
            ("docs_aggregations", 'region="aws-us-west-2", # choose best'),
            ("docs_aggregations", "ns.query({ aggregate_by: { count_by_color_and_size:"),
            ("docs_aggregations", "multilang --> ```bash curl"),
            ("docs_aggregations", "QueryGroupByForEachUnique { public static"),
            ("docs_aggregations", "}], ) puts result.aggregation_groups"),
            ("docs_query", "To count, sum or"),
            ("docs_quickstart", "Stay in the same"),
            ("README.md", "Groups come in the"),
        ],
    ),
    (
        "my results miss documents i just wrote",
        [
            ("docs_architecture", "However, you can configure"),
            ("docs_concepts", "Strong consistency ensures queries"),
            ("docs_guarantees", "This document serves as"),
            ("docs_query", "Controls the consistency level"),
        ],
    ),
    ("how big should the pieces of a long document be", [("docs_chunking", "If you are using")]),
    (
        "users should only find docs they have permision for",
        [
            ("docs_permissions", "When a namespace contains"),
            ("docs_permissions", "At query time, fetch"),
            ("docs_permissions", "To mark a document"),
        ],
    ),
    (
        "how do i know if the vector search is accurate enough",
        [
            ("docs_concepts", "Recall is a metric"),
            ("docs_recall", "Measure the recall of"),
            ("docs_vector", "SPFresh vector index for"),
            ("README.md", "A server also samples"),
            ("README.md", "The endpoint takes stored"),
        ],
    ),
    (
        "separate namespace for every unit test",
        [
            ("docs_testing", "In your tests and"),
            ("docs_testing", "the test namespace. name"),
            ("docs_testing", "TpufTest.java package com.turbopuffer.docs; import"),
            ("docs_testing", "import pytest import string"),
            ("docs_testing", "is needed. pass def"),
            ("docs_testing", "Always delete the namespace"),
            ("docs_testing", "Catch panics from failed"),
            ("docs_testing", "expect, test, beforeEach, afterEach,"),
        ],
    ),
    (
        "get all documents out of a namespace",
        [
            ("docs_export", "To get every document"),
            ("docs_export", "Filter on IDs greater"),
            ("docs_export", "add package Turbopuffer using"),
            ("docs_export", "var lastID any for"),
            ("docs_export", "Export { public static"),
            ("docs_export", "if last_id is not"),
            ("docs_export", "The API key is"),
            ("docs_export", "const tpuf = new"),
            ("docs_export", "API key with the"),
            ("README.md", "The file is one"),
        ],
    ),
    (
        "what hapens when im sending too many requests",
        [
            ("docs_errors", "The namespace or server"),
            ("docs_errors", "One namespace is receiving"),
            ("docs_errors", "If writes arrive faster"),
            ("docs_errors", "Your namespace has reached"),
            ("docs_errors", "You can also see"),
            ("README.md", "A query waits at"),
            ("README.md", "Exact kNN uses two"),
            ("README.md", "A lower cap can"),
        ],
    ),
    (
        "rerank results with a model",
        [
            ("docs_hybrid", "With native reranking, set"),
            ("docs_quickstart", "The query retrieves candidates"),
            ("docs_quickstart", "with a model curl"),
            ("docs_quickstart", "a model res, err"),
            ("docs_quickstart", "with a model result"),
            ("docs_quickstart", "with a model let"),
            ("docs_reranking", "Reranking models judge relevance"),
            ("docs_reranking", '100, include_attributes: ["text"], rerank_by:'),
            ("docs_reranking", "The response includes the"),
            ("docs_reranking", "BM25 and vector search,"),
            ("docs_reranking", "query, }, limit: 10,"),
        ],
    ),
    (
        "one big namespace or many small ones for my tenants",
        [
            ("docs_concepts", "A namespace is an"),
            ("docs_performance", "The rule of thumb"),
            ("docs_tradeoffs", "While you can create"),
            ("docs_tradeoffs", "Low scale, free tier"),
        ],
    ),
    (
        "connect from our aws vpc without going over the public internet",
        [
            ("docs_private-networking", "VPC, so you can"),
            ("docs_private-networking", "AWS account id or"),
            ("docs_security", "This feature is available"),
        ],
    ),
    (
        "are you soc 2 and hipaa compliant",
        [
            ("docs_byoc", "Type 2 compliance, with"),
            ("docs_security", "Type 2 audits of"),
            ("docs_security", "Customers who wish to"),
        ],
    ),
    (
        "steady high traffic on one namespace, can i reserve machines for it",
        [
            ("docs_performance", "For sustained high query"),
            ("docs_pinning", "GB-hour instead of per-query"),
            ("docs_pinning", "That is the right"),
            ("docs_pinning", "This is the simplest"),
            ("docs_pinning", "Pinning is a good"),
            ("docs_pinning", "You turn pinning on"),
        ],
    ),
    (
        "regex search on a field",
        [
            ("docs_quickstart", "Regex filter — matches"),
            ("docs_concepts", "The index allows us"),
            ("docs_filtering", "For fast case-insensitive matching"),
            ("docs_filtering", "Trigram index + post-filter"),
            ("docs_quickstart", "To combine vector and"),
            ("docs_schema", "For a new attribute,"),
        ],
    ),
    ("newer documents should rank higher", [("docs_fts", "For example, to boost")]),
    (
        "embed text automatically without calling openai myself",
        [
            ("docs_embedding", "Native embeddings convert your"),
            ("docs_embedding", "a text # attribute"),
            ("docs_embedding", "your favorite model embed:"),
            ("docs_embedding", "on a text attribute"),
            ("docs_quickstart", "To combine vector and"),
            ("README.md", "This SDK example runs"),
            ("README.md", "The example requires the"),
            ("README.md", "For a separate model"),
            ("README.md", "Task | Required settings"),
        ],
    ),
    (
        "who deleted my namespace? is that logged somewhere",
        [("docs_audit-logs", "Scale and Enterprise plans."), ("docs_audit-logs", "Action | Actor |")],
    ),
    (
        "can i change the type of an attribute later",
        [
            ("docs_export", "To make those changes,"),
            ("docs_schema", "You can change these"),
            ("docs/API-MAP.md", "BM25 finds old and"),
            ("proofs/README-schema.md", "The code widens no"),
        ],
    ),
    (
        "sort by date instead of relevance",
        [
            ("docs_query", "ANN and kNN queries"),
            ("docs_query", "For example, to order"),
            ("docs_query", '[ "timestamp", "desc" ],'),
            ("docs_query", "Limit = 1000, IncludeAttributes"),
            ("docs_query", "March 1, 2024 OrderBy:"),
            ("docs_query", "QueryOrdering { public static"),
            ("docs_query", "in descending order limit=1000,"),
            ("docs_query", "3, 1, 0, 0, 0),"),
            ("docs_query", "March 1, 2024 .filters(Filter::lt("),
            ("docs_query", "6, vector: null, title:"),
        ],
    ),
    (
        "run turbopuffer in my own cloud account",
        [
            ("docs_byoc", "AWS, GCP, or Azure"),
            ("docs_byoc", "Both deployment types run"),
            ("docs_byoc", "BYOC deployments are run"),
            ("docs_single-tenant", "Shared with other customers"),
            ("docs_single-tenant", "must also run in"),
            ("docs_single-tenant", "All documentation in one"),
        ],
    ),
    (
        "how can it be fast if everything is on s3",
        [
            ("docs_architecture", "API routes to a"),
            ("docs_architecture", "When the namespace is"),
            ("docs_concepts", "After a cold query,"),
            ("docs_concepts", "All durable state in"),
            ("docs_guarantees", "This means there is"),
        ],
    ),
    ("how do i run reef with docker", [("README.md", "From the repository root,")]),
    (
        "how to back up the reef database and restore it",
        [
            ("README.md", "API and checks the"),
            ("README.md", "To test recovery, start"),
            ("README.md", "KiB and writes those"),
            ("README.md", "Any tool that copies"),
            ("README.md", "The next backup reads"),
        ],
    ),
    (
        "db file keeps growing even after deleting stuff, how to shrink it",
        [("README.md", "WAL size. New databases"), ("README.md", "For an old database,")],
    ),
    ("how much ram do i need for 100k vectors", [("README.md", "MB after ingest at")]),
    (
        "give an api key read only access to just one namespace",
        [("README.md", "For scoped access, point"), ("README.md", "A grant says which")],
    ),
    ("rotate reef api keys without restarting", [("README.md", "To add, change or")]),
    (
        "which setting limits how many queries run at once",
        [
            ("docs_byoc_configuration", "This protects the node"),
            ("README.md", "WAL size that triggers"),
            ("README.md", "A query waits at"),
            ("README.md", "A lower cap can"),
        ],
    ),
    (
        "use my own embedding server with reef",
        [
            ("README.md", "JSON object of additional"),
            ("README.md", "For a separate model"),
            ("README.md", "Task | Required settings"),
            ("README.md", "JSON object at the"),
        ],
    ),
    (
        "what turbopuffer features does reef not have",
        [
            ("docs/API-MAP.md", "What is missing or partial, by value"),
            ("docs/FEATURE-GAPS.md", "1. Documented behaviour that Reef lacks"),
            ("README.md", "A new database file"),
            ("docs/API-MAP.md", "Without the rows that"),
            ("docs/SINGLE-INSTANCE-ROADMAP.md", "What to tell users"),
        ],
    ),
    (
        "what do i have to do when upgrading reef to a new release",
        [
            ("README.md", "Record the answers of"),
            ("README.md", "The index format is"),
            ("README.md", "The trigrams of 30,000"),
        ],
    ),
    (
        "is ann in reef exact or approximate",
        [
            ("HANDOFF.md", "ANN is exact for"),
            ("README.md", "ANN compares every vector"),
            ("README.md", "A trial that does"),
            ("README.md", "IVF clusters probed per"),
            ("README.md", "ANN is exact by"),
        ],
    ),
    (
        "prometheus metrics for monitoring reef",
        [
            ("README.md", "A dedicated metrics grant"),
            ("README.md", "With the same setting"),
            ("README.md", "Track query rejections, timeouts,"),
            ("README.md", "Writes and space |"),
            ("README.md", "State and result of"),
        ],
    ),
    (
        "why do writes sometimes come back with 503",
        [
            ("COMPATIBILITY.md", "Query timeouts, a full"),
            ("README.md", "WAL size that triggers"),
            ("docs/PLAN-USE-CASES.md", "A75 and A78 of"),
        ],
    ),
    (
        "check that the index isnt corrupted",
        [
            ("README.md", "The trigrams of 30,000"),
            ("README.md", "A checked copy of"),
            ("README.md", "To regenerate derived data"),
        ],
    ),
    (
        "what exactly is proven in lean",
        [
            ("VERIFICATION.md", "> Formal models"),
            ("README.md", "The models are proven"),
            ("VERIFICATION.md", "The models are proven"),
            ("VERIFICATION.md", "How it is tied"),
            ("VERIFICATION.md", "Queries that call a"),
            ("VERIFICATION.md", "Floating point distances and"),
            ("VERIFICATION.md", "HTTP, which belong to"),
            ("VERIFICATION.md", "the model of a"),
            ("VERIFICATION.md", "Several attributes at once,"),
            ("VERIFICATION.md", "A load stopped by"),
            ("VERIFICATION.md", "None of its own."),
            ("VERIFICATION.md", "The upgrade of older"),
            ("VERIFICATION.md", "AES-GCM is a third-party"),
            ("VERIFICATION.md", "of the sort, ties"),
            ("VERIFICATION.md", "SQL of the other"),
            ("VERIFICATION.md", "BM25, distances and formulas"),
            ("VERIFICATION.md", "Its cursor, SQL and"),
            ("VERIFICATION.md", "It also shows that"),
            ("VERIFICATION.md", "Its build is not"),
            ("VERIFICATION.md", "Branches beyond ownership, write"),
            ("VERIFICATION.md", "Bounds for several terms"),
            ("VERIFICATION.md", "A missing lock would"),
            ("VERIFICATION.md", "The index names a"),
            ("VERIFICATION.md", "The meaning of word"),
        ],
    ),
    (
        "how did they test that the index gives the same answers as a full scan",
        [
            ("VERIFICATION.md", "Every test, with short"),
            ("VERIFICATION.md", "Index and scan give"),
            ("VERIFICATION.md", "Rows, scores, errors and,"),
            ("VERIFICATION.md", "It takes only the"),
            ("VERIFICATION.md", "These tests compare complete"),
            ("VERIFICATION.md", "IVF recall depends on"),
        ],
    ),
    (
        "does encryption in reef really hide everything on disk, what stays readable",
        [("README.md", "On the first write,"), ("docs/API-MAP.md", "Key names point to")],
    ),
    (
        "would more processes make reads faster",
        [
            ("docs/NEXT.md", "Not now. Real use"),
            ("docs/reports/r10/round-4/reader-processes.md", "It is not built."),
            ("docs/reports/r10/round-4/reader-processes.md", "Four readers beat two"),
            ("docs/reports/r10/round-4/reader-processes.md", "For throughput two more"),
        ],
    ),
    (
        "how fast is reef compared to blowfish",
        [
            ("benchmarks/results/single-instance.md", "RSS before restart, MiB"),
            ("benchmarks/results/single-instance.md", "Blowfish indexes in the"),
            ("benchmarks/results/single-instance.md", "MB of JSON per"),
            ("benchmarks/results/single-instance.md", "All four runs completed"),
        ],
    ),
    (
        "how do i know the server has finished starting up",
        [
            ("README.md", "The index format is"),
            ("README.md", "A namespace whose index"),
            ("README.md", "Startup recovery and backfill"),
            ("docs/history/reports/r2-ops.md", "a tag filter on"),
        ],
    ),
]


def blocks(markdown):
    """Yield (heading path, text) for each paragraph, list or code block of a Markdown page."""
    path, lines, fenced = [], [], False
    for line in markdown.splitlines():
        fence = line.lstrip().startswith("```")
        heading = None if fenced else re.match(r"(#{1,6}) +(.+)", line)
        if heading or (not line.strip() and not fenced):
            if lines:
                yield " > ".join(path), "\n".join(lines)
            lines = []
            if heading:
                path = path[: len(heading[1]) - 1] + [heading[2].strip()]
            continue
        lines.append(line)
        fenced ^= fence
    if lines:
        yield " > ".join(path), "\n".join(lines)


def pieces(text):
    """Cut a block that is longer than the target at line ends, then at spaces."""
    part = ""
    for line in text.splitlines(keepends=True):
        for piece in re.findall(rf".{{1,{TARGET_CHARACTERS}}}(?:\s|$)|\S+\s?", line, re.DOTALL):
            if part and len(part) + len(piece) > TARGET_CHARACTERS:
                yield part.rstrip()
                part = ""
            part += piece
    if part.strip():
        yield part.rstrip()


def chunks(document, source, markdown):
    """Passages of about 250 tokens that start with their heading path and never span two sections."""
    current, body = None, ""
    found = []
    for path, block in blocks(markdown):
        for piece in pieces(block):
            if body and (path != current or len(body) + len(piece) > TARGET_CHARACTERS):
                found.append((current, body))
                body = ""
            current = path
            body = f"{body}\n\n{piece}" if body else piece
    if body:
        found.append((current, body))
    return [
        {"source": source, "document": document, "text": f"{path or document}\n\n{body}"}
        for path, body in found
        if len(body) > 60
    ]


def corpus(args):
    """Cut both documentations into passages, drop repeated ones and write them to `chunks.jsonl`."""
    found = []
    for path in sorted(Path(args.pages).glob("*.md")):
        found += chunks(path.stem, "turbopuffer", path.read_text())
    root = Path(args.repository)
    for path in sorted(root.rglob("*.md")):
        found += chunks(str(path.relative_to(root)), "reef", path.read_text())
    unique = list({chunk["text"]: chunk for chunk in reversed(found)}.values())[::-1]
    with open(args.work / "chunks.jsonl", "w") as out:
        for number, chunk in enumerate(unique):
            out.write(json.dumps({"id": number} | chunk) + "\n")
    sizes = [len(chunk["text"]) for chunk in unique]
    return {
        "chunks": len(unique),
        "repeated": len(found) - len(unique),
        "characters": sum(sizes),
        "median_characters": float(np.median(sizes)),
        "by_source": {s: sum(c["source"] == s for c in unique) for s in ("turbopuffer", "reef")},
    }


def read_key(args):
    """The OpenRouter key from the file or the environment."""
    if args.key_file:
        return Path(args.key_file).read_text().strip()
    return os.environ["OPENROUTER_API_KEY"]


def usage(client):
    """The US dollars this key has spent."""
    return client.get("/key").raise_for_status().json()["data"]["usage"]


def text_schema(args):
    """The columns of a passage with a vector that the client supplies."""
    return {
        "text": {"type": "string", "full_text_search": True},
        "vector": f"[{args.dims}]f32",
        "source": "string",
        "document": "string",
    }


def paid(args):
    """Whether the embedding server is OpenRouter, which needs a key and costs money."""
    return args.embed_url == OPENROUTER


def asked(args):
    """The questions as the embedding model gets them."""
    return [args.query_prefix + question for question, _ in QUESTIONS]


class Vectors:
    """Vectors kept on disk, one array file per paid request."""

    def __init__(self, args):
        self.shape = f"{args.model}/{args.dims}"
        self.folder = args.work / "vectors"
        self.folder.mkdir(exist_ok=True)
        self.known = {}
        for path in sorted(self.folder.glob("*.npz")):
            with np.load(path) as data:
                self.known |= dict(zip(data["names"].tolist(), data["vectors"], strict=True))

    def name(self, text):
        """The name of a text's vector in the cache."""
        return hashlib.sha256(f"{self.shape}/{text}".encode()).hexdigest()

    def missing(self, texts):
        """The different texts that have no kept vector."""
        return [text for text in dict.fromkeys(texts) if self.name(text) not in self.known]

    def keep(self, texts, vectors):
        names = [self.name(text) for text in texts]
        vectors = np.asarray(vectors, np.float32)
        np.savez(self.folder / f"{names[0]}.npz", names=np.array(names), vectors=vectors)
        self.known |= dict(zip(names, vectors, strict=True))

    def of(self, texts):
        return np.stack([self.known[self.name(text)] for text in texts])


def embed_batch(client, args, batch):
    """The vectors of some texts, their tokens and the seconds it took."""
    start = time.perf_counter()
    body = {"model": args.model, "input": batch, "dimensions": args.dims, "encoding_format": "float"}
    answer = client.post("embeddings", json=body).raise_for_status().json()
    seconds = time.perf_counter() - start
    data = sorted(answer["data"], key=lambda item: item["index"])
    if len(data) != len(batch) or any(len(item["embedding"]) != args.dims for item in data):
        raise SystemExit("The server returned another number or size of vectors than asked for")
    return [item["embedding"] for item in data], answer["usage"]["prompt_tokens"], seconds


def embed(args):
    """Embed the passages and questions that have no kept vector, at OpenRouter within the budget."""
    store = Vectors(args)
    missing = store.missing([passage["text"] for passage in load(args)] + asked(args))
    headers = {"Authorization": f"Bearer {read_key(args)}"} if paid(args) else {}
    with httpx.Client(base_url=args.embed_url, headers=headers, timeout=120) as client:
        price, before = 0, None
        if paid(args):
            models = client.get("/embeddings/models").raise_for_status().json()["data"]
            price = next(float(m["pricing"]["prompt"]) for m in models if m["id"] == args.model)
            before = usage(client)
        expected = sum(len(text.encode()) for text in missing) / 3 * price
        if expected > args.budget:
            raise SystemExit(f"Expected cost {expected:.4f} USD is above the budget {args.budget}")
        tokens, seconds = 0, []
        for first in range(0, len(missing), args.batch):
            batch = missing[first : first + args.batch]
            vectors, count, took = embed_batch(client, args, batch)
            store.keep(batch, vectors)
            tokens += count
            seconds.append(took)
            if tokens * price > args.budget:
                raise SystemExit("The budget is spent; the vectors so far are kept")
        after = usage(client) if paid(args) else None
    result = {
        "sent": len(missing),
        "tokens": tokens,
        "tokens_per_second": round(tokens / sum(seconds)) if seconds else None,
        "seconds_per_request": summary(seconds) if seconds else None,
    }
    if paid(args):
        result |= {
            "expected_usd_at_most": round(expected, 5),
            "price_times_tokens_usd": round(tokens * price, 5),
            "usage_before": before,
            "usage_after": after,
        }
    return result


def load(args):
    """The passages in the order of their ids."""
    return [json.loads(line) for line in open(args.work / "chunks.jsonl")]


def plain(text):
    return " ".join(text.split())


def labels(passages):
    """For each question the ids of the passages that answer it."""
    texts = {}
    for passage in passages:
        texts.setdefault(passage["document"], []).append((passage["id"], plain(passage["text"])))
    found = []
    for question, answers in QUESTIONS:
        ids = set()
        for document, phrase in answers:
            matches = {i for i, text in texts.get(document, []) if plain(phrase) in text}
            if not matches:
                raise SystemExit(f"No passage of {document} holds {phrase!r} ({question!r})")
            ids |= matches
        found.append(ids)
    return found


def packed(vector):
    """A vector in the base64 form of the API: little-endian float32."""
    return base64.b64encode(np.asarray(vector, "<f4").tobytes()).decode()


def summary(seconds):
    """Percentiles in milliseconds."""
    values = np.array(seconds) * 1000
    marks = {f"p{p}_ms": round(float(np.percentile(values, p)), 1) for p in (50, 95, 99)}
    return marks | {"max_ms": round(float(values.max()), 1), "n": len(values)}


def connect(server):
    """An SDK client without retries, so that a refusal is seen."""
    return turbopuffer.Turbopuffer(api_key=server.key, base_url=server.url, timeout=120, max_retries=0)


def write(space, passages, vectors, schema, size=500):
    """Upsert passages with their vectors and return the seconds it took."""
    start = time.perf_counter()
    for first in range(0, len(passages), size):
        rows = [
            passage | {"vector": packed(vector)}
            for passage, vector in zip(
                passages[first : first + size], vectors[first : first + size], strict=True
            )
        ]
        space.write(upsert_rows=rows, schema=schema, distance_metric="cosine_distance")
    return time.perf_counter() - start


def settle(server):
    """Wait until the background workers of the server have no job left."""
    start = time.perf_counter()
    while time.perf_counter() - start < 1200:
        jobs = [
            float(line.split()[-1])
            for line in server.client.get("/metrics").text.splitlines()
            if line.startswith(("reef_worker_jobs_waiting", "reef_worker_jobs_running"))
        ]
        if not sum(jobs):
            break
        time.sleep(0.5)
    return time.perf_counter() - start


def body(kind, vector, text, limit=10, filters=None):
    """One search of a kind: `vector`, `bm25` or `hybrid` (reciprocal rank fusion of 50 and 50)."""
    common = {"filters": filters} if filters else {}
    near = {"rank_by": ["vector", "ANN", vector], "limit": limit} | common
    words = {"rank_by": ["text", "BM25", text], "limit": limit} | common
    if kind == "hybrid":
        queries = [near | {"limit": 50}, words | {"limit": 50}]
        return {"queries": queries, "rerank_by": ["RRF"], "limit": limit}
    return near if kind == "vector" else words


def ask(space, spec):
    """Seconds and row ids of one search."""
    start = time.perf_counter()
    if "queries" in spec:
        answer = space.multi_query(**spec)
        rows = answer.results[0].rows
    else:
        rows = space.query(**spec).rows
    return time.perf_counter() - start, [row.id for row in rows or []]


class Exact:
    """The exact ranking by cosine distance in double precision."""

    def __init__(self, vectors):
        self.vectors = np.asarray(vectors, np.float32)
        self.norms = np.sqrt(np.einsum("ij,ij->i", self.vectors, self.vectors, dtype=np.float64))

    def distances(self, query):
        query = np.asarray(query, np.float64)
        parts = [
            self.vectors[first : first + 20_000].astype(np.float64) @ query
            for first in range(0, len(self.vectors), 20_000)
        ]
        return 1 - np.concatenate(parts) / self.norms / np.linalg.norm(query)

    def nearest(self, query, mask=None, count=10):
        """The ids of the nearest `count` rows, with every row tied with the last one."""
        distances = self.distances(query)
        if mask is not None:
            distances = np.where(mask, distances, np.inf)
        count = min(count, int(np.isfinite(distances).sum()))
        cutoff = np.partition(distances, count - 1)[count - 1]
        return np.flatnonzero(distances <= cutoff + 1e-7).tolist()

    def recall(self, query, ids, mask=None, count=10):
        """The share of the nearest `count` rows found, where rows tied with the last one count too."""
        return found(ids, self.nearest(query, mask, count), count)


def found(ids, nearest, count=10):
    """The share of `nearest`, a result of Exact.nearest, among the first `count` ids."""
    return len(set(ids[:count]) & set(nearest)) / min(count, len(nearest))


def quality(rankings, wanted):
    """Shares of questions with an answer among the first 1, 5 and 10, and the mean reciprocal rank."""
    ranks = [
        next((place for place, i in enumerate(ids, 1) if i in answers), None)
        for ids, answers in zip(rankings, wanted, strict=True)
    ]
    hits = {
        f"hit@{k}": round(sum(r is not None and r <= k for r in ranks) / len(ranks), 3)
        for k in (1, 5, 10)
    }
    return hits | {"mrr@10": round(sum(1 / r for r in ranks if r) / len(ranks), 3)}, ranks


class Corpus:
    """The passages, the questions, their vectors and the labels."""

    def __init__(self, args, labelled=True):
        store = Vectors(args)
        self.passages = load(args)
        self.questions = [question for question, _ in QUESTIONS]
        self.vectors = store.of([passage["text"] for passage in self.passages])
        self.asked = store.of(asked(args))
        self.exact = Exact(self.vectors)
        self.wanted = labels(self.passages) if labelled else None

    def bodies(self, kind, limit=10, filters=None):
        """One search of a kind for each question."""
        for question, vector in zip(self.questions, self.asked, strict=True):
            yield body(kind, vector.tolist(), question, limit, filters)


def fresh(args, name):
    """An empty folder for the database of one phase."""
    folder = args.work / name
    shutil.rmtree(folder, ignore_errors=True)
    return folder


def pool(args):
    """Print the first --depth passages of each ranking that no label names, for judging."""
    corpus = Corpus(args)
    with Server(fresh(args, "pool"), environment(args)) as server:
        space = connect(server).namespace("documentation")
        write(space, corpus.passages, corpus.vectors, text_schema(args))
        settle(server)
        found = [
            [ask(space, spec)[1] for spec in corpus.bodies(kind, args.depth)]
            for kind in ("vector", "bm25", "hybrid")
        ]
    for number, question in enumerate(corpus.questions):
        print(f"\n=== {number} {question} (labels {sorted(corpus.wanted[number])})")
        for i in dict.fromkeys(i for ranking in found for i in ranking[number]):
            if i not in corpus.wanted[number]:
                text = plain(corpus.passages[i]["text"])
                print(f"[{i}] {corpus.passages[i]['document']}: {text[: args.characters]}")


def words(args):
    """Answer quality when the text column removes stop words and stems, which it does not by default."""
    corpus = Corpus(args)
    schema = text_schema(args)
    schema["text"] |= {"full_text_search": {"stemming": True, "remove_stopwords": True}}
    with Server(fresh(args, "words"), environment(args)) as server:
        space = connect(server).namespace("documentation")
        write(space, corpus.passages, corpus.vectors, schema)
        settle(server)
        return {
            kind: quality(rounds(space, corpus, kind, 1)[1], corpus.wanted)[0]
            for kind in ("bm25", "hybrid")
        }


def rounds(space, corpus, kind, repeats, filters=None):
    """Ask every question `repeats` times on one connection; return the seconds and the first answers."""
    seconds, answers = [], []
    for repeat in range(repeats):
        for spec in corpus.bodies(kind, filters=filters):
            took, ids = ask(space, spec)
            seconds.append(took)
            if not repeat:
                answers.append(ids)
    return seconds, answers


def search(args):
    """Answer quality, recall against the exact ranking, filtered search and latency."""
    corpus = Corpus(args)
    source = np.array([passage["source"] for passage in corpus.passages])
    document = np.array([passage["document"] for passage in corpus.passages])
    every = np.ones(len(source), bool)
    filters = {
        "none": (None, every),
        "source reef": (["source", "Eq", "reef"], source == "reef"),
        "source turbopuffer": (["source", "Eq", "turbopuffer"], source == "turbopuffer"),
        "one document": (["document", "Eq", "docs_write"], document == "docs_write"),
        "not one document": (["document", "NotEq", "docs_write"], document != "docs_write"),
    }
    result = {"passages": len(corpus.passages), "questions": len(corpus.questions)}
    folder = fresh(args, "search")
    with Server(folder, environment(args)) as server:
        space = connect(server).namespace("documentation")
        result["write_seconds"] = round(
            write(space, corpus.passages, corpus.vectors, text_schema(args)), 1
        )
        result["settle_seconds"] = round(settle(server), 1)
        result["database_mb"] = round(server.disk() / 1e6, 1)
        ask(space, next(corpus.bodies("hybrid")))
        rankings, ranks = {}, {}
        for kind in ("vector", "bm25", "hybrid"):
            seconds, rankings[kind] = rounds(space, corpus, kind, args.repeats)
            shares, ranks[kind] = quality(rankings[kind], corpus.wanted)
            result[kind] = shares | summary(seconds)
        result["filters"] = {}
        for name, (condition, mask) in filters.items():
            seconds, answers = rounds(space, corpus, "vector", args.repeats, condition)
            recalls = [
                corpus.exact.recall(vector, ids, mask)
                for vector, ids in zip(corpus.asked, answers, strict=True)
            ]
            outside = sum(not mask[i] for ids in answers for i in ids)
            result["filters"][name] = {
                "rows": int(mask.sum()),
                "recall@10": round(float(np.mean(recalls)), 4),
                "worst": min(recalls),
                "rows_outside": outside,
            } | summary(seconds)
    result["questions_without_an_answer_in_10"] = {
        kind: [q for q, r in zip(corpus.questions, ranks[kind], strict=True) if r is None]
        for kind in ranks
    }
    return result


def scan(args):
    """Compare the answers of the database of `search` with those of a server that reads every document."""
    corpus = Corpus(args)
    checked = [
        (kind, condition)
        for kind in ("vector", "bm25", "hybrid")
        for condition in (None, ["source", "Eq", "reef"])
    ]
    found = []
    for extra in ({}, {"REEF_INDEX": "0"}):
        with Server(args.work / "search", environment(args, extra)) as server:
            space = connect(server).namespace("documentation")
            settle(server)
            found.append([rounds(space, corpus, kind, 1, condition)[1] for kind, condition in checked])
    pairs = [(a, b) for one, other in zip(*found, strict=True) for a, b in zip(one, other, strict=True)]
    return {"searches": len(pairs), "searches_that_differ": sum(a != b for a, b in pairs)}


def environment(args, extra=None):
    """The variables of a benchmark server: one thread per vector search, then --server-env."""
    given = dict(item.split("=", 1) for item in args.server_env)
    return {"OPENBLAS_NUM_THREADS": "1"} | (extra or {}) | given


def hook(args):
    """Let Reef call the embedding server itself, for the search text and for a part of the passages."""
    corpus = Corpus(args)
    provider = {
        "REEF_EMBED_URL": f"{args.embed_url}/embeddings",
        "REEF_MODEL_ERROR_DETAIL": "1",
        "REEF_EMBED_MAX_INPUTS": str(args.batch),
    }
    if not paid(args):
        shape = {"default_dims": args.dims, "dtypes": ["f16", "f32"]}
        prefix = {"query_template": {"prefix": args.query_prefix}} if args.query_prefix else {}
        env = provider | {"REEF_EMBED_MODELS": json.dumps({args.model: shape | prefix})}
        return {
            "single_model": hook_search(args, corpus, env),
            "named_model": hook_named(args, corpus, env),
        }
    key = read_key(args)
    provider |= {"REEF_EMBED_TOKEN": key, "REEF_MODEL_PROXY": "env"}
    single = provider | {"REEF_EMBED_MODEL": args.model, "REEF_EMBED_DIMS": str(args.dims)}
    named = provider | {"REEF_EMBED_MODELS": json.dumps({args.model: {}})}
    with httpx.Client(base_url=OPENROUTER, headers={"Authorization": f"Bearer {key}"}) as client:
        result = {"usage_before": usage(client)}
        result["single_model"] = hook_search(args, corpus, single)
        result["named_model"] = hook_named(args, corpus, named)
        result["wrong_token"] = hook_refused(args, single | {"REEF_EMBED_TOKEN": "not-a-key"})
        result["usage_after"] = usage(client)
    return result


def rerank(args):
    """Answer quality and latency with the first rows of a ranking put in order by a reranking model."""
    corpus = Corpus(args)
    env = {
        "REEF_RERANK_URL": args.rerank_url,
        "REEF_RERANK_MODEL": args.rerank_model,
        "REEF_MODEL_ERROR_DETAIL": "1",
        "REEF_QUERY_TIMEOUT_SECONDS": "60",
        "REEF_RERANK_TIMEOUT_SECONDS": "60",
    }
    rankings, ranks = {}, {}
    result = {"rerank_model": args.rerank_model, "candidates": args.candidates}
    with Server(fresh(args, "rerank"), environment(args, env)) as server:
        space = connect(server).namespace("documentation")
        write(space, corpus.passages, corpus.vectors, text_schema(args))
        settle(server)
        for kind in ("vector", "hybrid"):
            seconds, rankings[kind] = rounds(space, corpus, kind, args.repeats)
            shares, ranks[kind] = quality(rankings[kind], corpus.wanted)
            result[kind] = shares | summary(seconds)
            name = f"{kind} reranked"
            seconds, rankings[name] = [], []
            for question, spec in zip(
                corpus.questions, corpus.bodies(kind, args.candidates), strict=True
            ):
                queries = spec.get("queries", [spec])
                each = args.candidates // len(queries)
                took, ids = ask(
                    space,
                    {
                        "queries": [query | {"limit": each} for query in queries],
                        "rerank_by": {
                            "model": args.rerank_model,
                            "query": question,
                            "attribute": "text",
                        },
                        "limit": 10,
                    },
                )
                seconds.append(took)
                rankings[name].append(ids)
            shares, ranks[name] = quality(rankings[name], corpus.wanted)
            result[name] = shares | summary(seconds)
    result["ranks"] = {
        question: [ranks[name][number] for name in ranks]
        for number, question in enumerate(corpus.questions)
    }
    return result


def embedding_schema(args):
    """The columns of a passage whose text Reef embeds."""
    schema = text_schema(args)
    schema["text"] |= {"embed": {"model": args.model, "attribute": "vector"}}
    return schema


def by_text(space, questions, kind="vector"):
    """Search by text alone; return the seconds, the row ids and the tokens that Reef sent."""
    seconds, answers, tokens = [], [], 0
    for question in questions:
        near = {"rank_by": ["text", "ANN", ["Embed", question]], "limit": 10}
        start = time.perf_counter()
        if kind == "hybrid":
            words = {"rank_by": ["text", "BM25", question], "limit": 50}
            queries = [near | {"limit": 50}, words]
            answer = space.multi_query(queries=queries, rerank_by=["RRF"], limit=10)
            rows = answer.results[0].rows
        else:
            answer = space.query(**near)
            rows = answer.rows
        seconds.append(time.perf_counter() - start)
        answers.append([row.id for row in rows])
        tokens += getattr(answer.performance, "embedding_tokens", None) or 0
    return seconds, answers, tokens


def hook_search(args, corpus, env):
    """Search by text over passages with known vectors, then write passages without vectors."""
    with Server(fresh(args, "hook"), environment(args, env)) as server:
        client = connect(server)
        space = client.namespace("documentation")
        write(space, corpus.passages, corpus.vectors, embedding_schema(args))
        settle(server)
        _, expected = rounds(space, corpus, "vector", 1)
        first, answers, tokens = by_text(space, corpus.questions)
        again, _, repeated = by_text(space, corpus.questions)
        _, expected_hybrid = rounds(space, corpus, "hybrid", 1)
        _, hybrid, _ = by_text(space, corpus.questions, "hybrid")
        part = corpus.passages[: args.hook_passages]
        written = client.namespace("written")
        start = time.perf_counter()
        for at in range(0, len(part), 100):
            written.write(
                upsert_rows=part[at : at + 100],
                schema=embedding_schema(args),
                distance_metric="cosine_distance",
            )
        took = time.perf_counter() - start
        rows = written.query(rank_by=["id", "asc"], limit=len(part), include_attributes=["vector"]).rows
        stored = np.array([row.vector for row in rows])
        client_side = corpus.vectors[: len(part)]
        cosine = (stored * client_side).sum(axis=1) / (
            np.linalg.norm(stored, axis=1) * np.linalg.norm(client_side, axis=1)
        )
        return {
            "questions_with_the_ten_of_the_client_side_vector": sum(
                set(a) == set(b) for a, b in zip(expected, answers, strict=True)
            ),
            "same_order_too": sum(a == b for a, b in zip(expected, answers, strict=True)),
            "same_ten_hybrid": sum(
                set(a) == set(b) for a, b in zip(expected_hybrid, hybrid, strict=True)
            ),
            "mean_recall@10": float(
                np.mean(
                    [corpus.exact.recall(v, ids) for v, ids in zip(corpus.asked, answers, strict=True)]
                )
            ),
            "quality": quality(answers, corpus.wanted)[0],
            "first_time": summary(first) | {"tokens": tokens},
            "same_text_again": summary(again) | {"tokens": repeated},
            "passages_embedded_by_reef": len(rows),
            "write_seconds": round(took, 2),
            "lowest_cosine_to_client_side": round(float(cosine.min()), 6),
        }


def hook_named(args, corpus, env):
    """Write and search with the model registered by its documented name, in its default precision."""
    part = corpus.passages[:40]
    with Server(fresh(args, "named"), environment(args, env)) as server:
        space = connect(server).namespace("named")
        schema = {k: v for k, v in embedding_schema(args).items() if k != "vector"}
        space.write(upsert_rows=part, schema=schema, distance_metric="cosine_distance")
        _, answers, tokens = by_text(space, corpus.questions[:5])
        exact = Exact(corpus.vectors[:40])
        return {
            "column": str(space.schema()["vector"].type),
            "recall@10": float(
                np.mean([exact.recall(corpus.asked[i], ids) for i, ids in enumerate(answers)])
            ),
            "tokens": tokens,
        }


def hook_refused(args, env):
    """What a client sees when the provider refuses the token."""
    with Server(fresh(args, "refused"), environment(args, env)) as server:
        space = connect(server).namespace("refused")
        try:
            space.write(upsert_rows=[{"id": 1, "text": "coral"}], schema=embedding_schema(args))
        except turbopuffer.APIStatusError as error:
            return {"status": error.status_code, "answer": error.response.text}
    return {"status": 200}


def grown(corpus, args):
    """The passages' vectors and synthetic copies of them, and the passage behind each row.

    A copy is a passage's vector moved by a part of the difference of two other passages, so that it
    stays in the directions that real vectors use.
    """
    rng = np.random.default_rng(args.seed)
    count, more = len(corpus.vectors), args.rows - len(corpus.vectors)
    origin = np.concatenate([np.arange(count), rng.integers(0, count, more)])
    ends = rng.integers(0, count, (2, more))
    copies = np.empty((more, args.dims), np.float32)
    for first in range(0, more, 10_000):
        part = slice(first, first + 10_000)
        moved = corpus.vectors[ends[0, part]] - corpus.vectors[ends[1, part]]
        copies[part] = corpus.vectors[origin[count:][part]] + args.noise * moved
    copies /= np.linalg.norm(copies, axis=1, keepdims=True)
    return np.concatenate([corpus.vectors, copies]), origin


LARGE_FILTERS = {"none": None, "source turbopuffer": ["source", "Eq", "turbopuffer"]}


def grow(args):
    """Write the passages and synthetic copies of their vectors into a database that `large` searches."""
    corpus = Corpus(args)
    vectors, origin = grown(corpus, args)
    rows = [
        {"id": i, "text": f"copy {i}", "source": passage["source"], "document": passage["document"]}
        for i, passage in enumerate(corpus.passages[j] for j in origin)
    ]
    with Server(fresh(args, "large"), environment(args)) as server:
        space = connect(server).namespace("documentation")
        took = write(space, rows, vectors, text_schema(args))
        waited = settle(server)
        size = server.disk()
    exact = Exact(vectors)
    masks = {
        "none": None,
        "source turbopuffer": np.array([row["source"] == "turbopuffer" for row in rows]),
    }
    nearest = {name: [exact.nearest(v, mask) for v in corpus.asked] for name, mask in masks.items()}
    (args.work / "nearest.json").write_text(json.dumps(nearest))
    kept = len(corpus.vectors)
    near = np.einsum("ij,ij->i", vectors[kept:], vectors[origin[kept:]])
    near /= np.linalg.norm(vectors[origin[kept:]], axis=1)
    return {
        "rows": len(rows),
        "real_rows": kept,
        "synthetic_rows": len(rows) - kept,
        "cosine_of_a_copy_to_its_passage": [
            round(float(np.percentile(near, p)), 3) for p in (5, 50, 95)
        ],
        "write_seconds": round(took, 1),
        "settle_seconds": round(waited, 1),
        "database_mb": round(size / 1e6),
    }


def plan(server, spec):
    """How Reef answers a search, from the header `x-reef-plan`."""
    path = "/v2/namespaces/documentation/query"
    return server.client.post(path, json=spec).headers.get("x-reef-plan")


def large(args):
    """Recall and latency of vector searches in the database of `grow`."""
    corpus = Corpus(args)
    nearest = json.loads((args.work / "nearest.json").read_text())
    result = {"server_env": args.server_env}
    with Server(args.work / "large", environment(args)) as server:
        space = connect(server).namespace("documentation")
        settle(server)
        for name, condition in LARGE_FILTERS.items():
            if condition and args.unfiltered:
                continue
            specs = list(corpus.bodies("vector", filters=condition))
            first = ask(space, specs[0])[0]
            seconds, answers = rounds(space, corpus, "vector", args.repeats, condition)
            recalls = [found(a, b) for a, b in zip(answers, nearest[name], strict=True)]
            result[name] = {
                "plan": plan(server, specs[0]),
                "recall@10": round(float(np.mean(recalls)), 4),
                "worst": round(min(recalls), 2),
                "synthetic_share": round(
                    float(np.mean([i >= len(corpus.vectors) for ids in answers for i in ids])), 3
                ),
                "first_search_ms": round(first * 1000),
            } | summary(seconds)
        result |= server.memory()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("phase", choices=PHASES)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--pages")
    parser.add_argument("--repository")
    parser.add_argument("--key-file")
    parser.add_argument("--embed-url", default=OPENROUTER, help="OpenAI-compatible server, up to /v1")
    parser.add_argument("--model", default=MODEL, help="Embedding model")
    parser.add_argument("--dims", type=int, default=DIMS, help="Size of its vectors")
    parser.add_argument("--query-prefix", default="", help="Instruction before each question")
    parser.add_argument("--batch", type=int, default=100, help="Texts per embedding request")
    parser.add_argument("--rerank-url", help="Full address of a Cohere-style reranking server")
    parser.add_argument("--rerank-model")
    parser.add_argument("--candidates", type=int, default=50, help="Rows that `rerank` puts in order")
    parser.add_argument("--budget", type=float, default=0.05, help="US dollars `embed` may spend")
    parser.add_argument("--repeats", type=int, default=5, help="Rounds over the questions when timing")
    parser.add_argument("--characters", type=int, default=600, help="Length of a passage in `pool`")
    parser.add_argument("--depth", type=int, default=5, help="Rows of each ranking in `pool`")
    parser.add_argument("--hook-passages", type=int, default=200, help="Passages that Reef embeds")
    parser.add_argument("--rows", type=int, default=100_001, help="Rows of `grow` with the copies")
    parser.add_argument("--unfiltered", action="store_true", help="Leave the filter out of `large`")
    parser.add_argument("--noise", type=float, default=0.35, help="Distance of a copy from its passage")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--server-env", action="append", default=[], metavar="NAME=VALUE")
    args = parser.parse_args()
    args.embed_url = args.embed_url.rstrip("/")
    args.query_prefix = args.query_prefix.replace("\\n", "\n")
    if args.phase == "rerank" and not (args.rerank_url and args.rerank_model):
        parser.error("rerank needs --rerank-url and --rerank-model")
    args.work.mkdir(parents=True, exist_ok=True)
    result = PHASES[args.phase](args)
    if result is not None:
        print(json.dumps(result, indent=1))


PHASES = {
    "corpus": corpus,
    "embed": embed,
    "pool": pool,
    "search": search,
    "scan": scan,
    "words": words,
    "hook": hook,
    "grow": grow,
    "large": large,
    "rerank": rerank,
}

if __name__ == "__main__":
    main()
