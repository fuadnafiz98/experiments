"""Inline demo/scenes.json into demo/player.html and write demo/build/index.html."""

import json
from pathlib import Path

DEMO = Path(__file__).resolve().parent


def main():
    scenes = json.loads((DEMO / "scenes.json").read_text())
    payload = json.dumps(scenes, ensure_ascii=False).replace("</", "<\\/")
    page = (DEMO / "player.html").read_text()
    marker = "/*SCENES_JSON*/"
    assert page.count(marker) == 1, "player.html must contain the scenes marker once"
    out = DEMO / "build" / "index.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(page.replace(marker, payload))
    total = sum(scene["duration"] for scene in scenes["scenes"]) + 12
    print(f"wrote {out}: {len(scenes['scenes'])} scenes, about {total:.0f}s")


if __name__ == "__main__":
    main()
