"""Regenerate the checked-in Markdown indexes with upstream PageIndex."""
import asyncio
import json
from pathlib import Path

from pageindex.page_index_md import md_to_tree

ROOT = Path(__file__).resolve().parents[1]


def compact(nodes):
    return [
        {
            "id": node["node_id"],
            "title": node["title"],
            "line": node["line_num"],
            "text": node.get("text", "").strip(),
            "children": compact(node.get("nodes", [])),
        }
        for node in nodes
    ]


async def main():
    index = []
    for path in sorted((ROOT / "corpus").glob("*.md")):
        tree = await md_to_tree(path, if_add_node_text="yes")
        index.append({"id": path.stem, "source": path.read_text(encoding="utf-8"), "nodes": compact(tree["structure"])})
    (ROOT / "corpus" / "index.json").write_text(
        json.dumps(index, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    asyncio.run(main())
