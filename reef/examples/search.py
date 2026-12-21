"""Write sample data and run real SDK queries against local Reef."""

import os
import uuid

from turbopuffer import Turbopuffer


def main():
    key = os.environ["REEF_API_KEY"]
    url = "http://127.0.0.1:8787"
    client = Turbopuffer(api_key=key, base_url=url, max_retries=0)
    ns = client.namespace("reef-demo-" + uuid.uuid4().hex)
    books = [
        ("A diver's guide to coral reefs", [0.98, 0.02], "guide"),
        ("The hidden life of kelp forests", [0.83, 0.17], "science"),
        ("Mapping coral bleaching from space", [0.72, 0.28], "science"),
        ("Coral reefs after dark", [0.94, 0.06], "science"),
        ("A field guide to desert plants", [0.02, 0.98], "guide"),
    ]
    try:
        result = ns.write(
            distance_metric="cosine_distance",
            schema={"title": {"type": "string", "full_text_search": True}},
            upsert_rows=[
                {"id": i, "title": title, "vector": vector, "section": section}
                for i, (title, vector, section) in enumerate(books, 1)
            ],
        )
        print(f"\n  Reef    /    {url}    /    {result.rows_affected} documents written")
        print("  " + "─" * 68)
        vec = dict(rank_by=("vector", "ANN", [1, 0]), top_k=3, include_attributes=["title"])
        text = dict(rank_by=("title", "BM25", "coral reefs"), top_k=3, include_attributes=["title"])
        results = ns.multi_query(queries=[vec, text]).results
        hybrid = ns.multi_query(queries=[vec, text], rerank_by=("RRF",), limit=3)
        for label, rows in [
            ("Vector search  /  cosine distance", results[0].rows),
            ('Text search    /  BM25 for "coral reefs"', results[1].rows),
            ("Hybrid search  /  reciprocal rank fusion", hybrid.results[0].rows),
        ]:
            print(f"\n  {label}")
            for rank, row in enumerate(rows, 1):
                print(f"    {rank}   {row['title']:<43} {row['$dist']:>10.5f}")
        print()
    finally:
        ns.delete_all()
        client.close()


if __name__ == "__main__":
    main()
