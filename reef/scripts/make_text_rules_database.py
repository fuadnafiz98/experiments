"""Write tests/data/text-rules-1.db.gz with the code of a release whose text rules had no number.

Run with PYTHONPATH=<release tree>/reef python scripts/make_text_rules_database.py <directory>. The
release made other tokens for Chinese and Japanese compounds, stopwords outside English, Dutch stems
and rare ASCII forms. tests/test_text_rules.py upgrades the database.
"""

import gzip
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

STOPPED = {"language": "german", "remove_stopwords": True}
SCHEMA = {
    "id": "uint",
    "zh": {"type": "string", "full_text_search": {"tokenizer": "smartcn"}},
    "ja": {"type": "string", "full_text_search": {"tokenizer": "kuromoji"}},
    "de": {"type": "string", "full_text_search": STOPPED},
    "nl": {"type": "string", "full_text_search": {"language": "dutch", "stemming": True}},
    "folded": {"type": "string", "full_text_search": {"ascii_folding": True}},
    "en": {"type": "string", "full_text_search": {"stemming": True, "remove_stopwords": True}},
    "vec": {"type": "[2]f32", "ann": True},
}
TEXTS = {
    "zh": [
        "南京市长江大桥",
        "上海浦东国际机场",
        "我在北京大学学习计算机科学",
        "长江很长",
        "国际机场很大",
    ],
    "ja": ["関西国際空港に行きました", "寿司を食べました", "空港は大きい", "日本経済新聞を読む"],
    "de": ["drei kleine Katzen", "die Katze", "aber drei Hunde", "der kleine Hund"],
    "nl": ["de fietsen", "een fiets", "twee huizen", "het huis"],
    "folded": ["ħello café", "hello", "cafe ƀar", "bar"],
    "en": ["three running cats", "the cat runs", "a small dog"],
    "body": ["drei kleine ħunde", "die hunde", "aber drei", "hello ħello"],
}
ROWS = 40


def documents(fields):
    return [
        {"id": number, "vec": [number, 1]}
        | {field: TEXTS[field][(number * 7 + number // 5) % len(TEXTS[field])] for field in fields}
        for number in range(ROWS)
    ]


def body(options):
    return {"body": {"type": "string", "full_text_search": options}}


def main():
    from reef import builder
    from reef.store import Store
    from reef.worker import MAINTAIN, Worker

    builder.GROUP_ROWS = 4
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory, "x.db")
        store = Store(path)
        store.worker = Worker(store, {builder.BUILD: None, MAINTAIN: None})

        def write(name, **request):
            with store.transaction(write=True) as db:
                store.write(db, name, request)

        def step(name):
            with store.transaction(write=True) as db:
                return builder._step_sets(store, db, name, 0.0)

        fields = [field for field in SCHEMA if field in TEXTS]
        write("settled", schema=SCHEMA, upsert_rows=documents(fields), distance_metric="cosine_distance")
        changes = {
            "starting": (True, STOPPED, 4),
            "changed": (True, {"ascii_folding": True}, None),
            "leaving": ({"ascii_folding": True}, True, 4),
        }
        for name, (before, after, steps) in changes.items():
            rows = documents(["body"])
            write(
                name, schema=SCHEMA | body(before), upsert_rows=rows, distance_metric="cosine_distance"
            )
            write(name, schema=body(after))
            for _ in range(steps or 1000):
                if step(name):
                    break
        with closing(sqlite3.connect(path)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            print(
                db.execute(
                    "SELECT name,kind,stored,field,config,state,cursor FROM field_sets"
                ).fetchall()
            )
            assert not db.execute("SELECT 1 FROM index_meta WHERE signature LIKE '%rules%'").fetchall()
        packed = gzip.compress(path.read_bytes(), mtime=0)
        Path(sys.argv[1], "text-rules-1.db.gz").write_bytes(packed)
        print(path.stat().st_size, "bytes, packed", len(packed))


if __name__ == "__main__":
    main()
