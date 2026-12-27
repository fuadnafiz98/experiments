"""Fingerprint all indexed pages. Extract candidates, including example-only names."""

import csv
import hashlib
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

out = Path(__file__).parent
docs = Path(os.environ["DOCS"])
index = Path(os.environ["LLMS"])
fetch = "--fetch" in sys.argv


def read(url, file):
    if fetch:
        file.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as res:
            data = res.read()
            assert b"<html" not in data[:512]
            file.write_bytes(data)
    return file.read_text()


urls = re.findall(
    r"https://turbopuffer\.com/(?:docs/)?[\w/-]+\.md", read("https://turbopuffer.com/llms.txt", index)
)
assert len(urls) == len(set(urls)) == 57


def write(name, head, rows):
    with (out / name).open("w") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(head.split())
        writer.writerows(rows)


pages = []
tokens = []
mapping = (out.parent / "API-MAP.md").read_text()
for url in urls:
    slug = url.split(".com/")[1].removeprefix("docs/").replace("/", "-")
    text = read(url, docs / slug)
    lines = text.splitlines()
    pages.append(
        (
            url,
            len(lines),
            hashlib.sha256(text.encode()).hexdigest(),
            len(re.findall(re.escape(url[:-3]) + r"(?=[#)])", mapping)),
        )
    )
    code = False
    for i, line in enumerate(lines, 1):
        if line.strip().startswith("```"):
            code = not code
            continue
        if not line.strip():
            continue
        kind = (
            "example"
            if code
            else "heading"
            if line.startswith("#")
            else "table"
            if line.startswith("|")
            else "note"
            if line.startswith((">", "[^"))
            else "text"
        )
        # Hash each source line to detect unnoticed drift without copying full pages.
        digest = hashlib.sha256(line.encode()).hexdigest()[:16]
        names = re.findall(
            r'(?:`|["\x27])([a-zA-Z_$][a-zA-Z_$0-9.-]{0,62})(?:`|["\x27])|\b([a-zA-Z_][\w]{0,60})\s*(?=[:=(])|\*\*([\w.$-]{1,60})\*\*',
            line,
        )
        for k in dict.fromkeys("".join(n) for n in names) or [""]:
            if re.search("(?i)(?:^sk-|^tpuf_|^tpuf-|^eyJ|^AKIA)", k):
                continue
            tokens.append((slug, i, kind, digest, k or "-"))
write("pages.tsv", "url lines sha256 map_links", pages)
write("locations.tsv", "source line context line_hash candidate", tokens)
print(len(pages), sum(p[1] for p in pages), len(tokens))
print([p[0].split("/")[-1] for p in pages if not p[3]])


def records(file):
    return [json.loads(s) for s in (out / file).read_text().splitlines()]


providers = records("providers.jsonl")
pair = [dict(records(file)) for file in ("wire.ndjson", "sdk.ndjson")]
md = (docs / "embedding.md").read_text().splitlines()
rank = (docs / "reranking.md").read_text().splitlines()
options = []
for i in range(0, len(providers), 2):
    a, b = providers[i : i + 2]
    m = a["model"]
    assert [a["via"], b["via"]] == ["http", "typed"] and m == b["model"]
    kind = "embed" if "config" in a else "rerank"
    probe = kind + " " + m
    assert all(x[probe][3] == 400 and "Unknown" in x[probe][4]["error"] for x in pair), pair[0][probe]
    if kind == "embed":
        pos = md.index("**`" + m + "`**")
        d = next(x for x in md[pos:] if x.startswith("- Dimensions:"))
        t = next(x for x in md[pos:] if x.startswith("- Data types:"))
        conf = a["config"]
        assert conf == b["config"]
        if isinstance(conf, str):
            n = int(re.search(r"(\d+) \(default\)", d)[1])
            typ = "default"
        else:
            n, typ = conf["dims"], conf["dtype"]
            assert str(n) in re.findall(r"\d+", d) and typ in t
        ref = f"embedding.md:{pos + 1}"
        if typ == "i8":
            assert all("f16 or f32" in str(x["error"]) for x in [a, b])
            status = "missing"
            observed = "requires f16 or f32"
        else:
            for x in [a, b]:
                assert x["type"] == f"[{n}]" + ("f16" if typ == "default" else typ), x
                assert x["upserted"] == 1 and x["rows"] == [{"id": 1, "$dist": 0.0}]
                assert [z["model"] for z in x["upstream"]] == [m, m]
                assert [z["dimensions"] for z in x["upstream"]] == [n, n]
            status = "partial"
            observed = a["type"] + ", id=1, dist=0"
    else:
        n = typ = "-"
        ref = "reranking.md:" + str(next(j for j, line in enumerate(rank, 1) if "`" + m + "`" in line))
        for x in [a, b]:
            assert [r["id"] for r in x["answer"]["rows"]] == [2, 1] and x["upstream"]["model"] == m
        status = "partial"
        observed = "ids 2,1"
    options.append((ref, m, n, typ, status, "400", observed, f"{i + 1}-{i + 2}"))
write(
    "model-options.tsv",
    "source model dims dtype status unconfigured configured providers_lines",
    options,
)
