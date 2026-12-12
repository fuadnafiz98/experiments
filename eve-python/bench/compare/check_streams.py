"""Second opinion on stream correctness: run eve-python's port of eve's stream
contract checker over every stream the driver saved, for every config.

usage: <eve-python venv>/bin/python check_streams.py <streams dir> <results dir>

Writes <results dir>/python-checker.json. The driver itself runs eve's own
TypeScript checker (results/<config>.json, "checker").
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

try:
    from eve_python.protocol.events.checker import create_stream_checker
    from eve_python.protocol.events.schemas import schema_violation
except ImportError as e:  # the core is being rewritten; say so and move on
    sys.exit(f"eve-python's stream checker is not importable ({e}); skipping")


def main(streams: Path, results: Path) -> None:
    out: dict[str, object] = {}
    for config in sorted(p for p in streams.iterdir() if p.is_dir()):
        first: Counter[str] = Counter()
        rules: Counter[str] = Counter()
        sessions = bad = lines = 0
        for f in sorted(config.glob("*.ndjson")):
            sessions += 1
            ck = create_stream_checker(validate=schema_violation)
            vs = []
            for i, text in enumerate(t for t in f.read_text().splitlines() if t.strip()):
                lines += 1
                vs.extend(ck.check(json.loads(text), i))
            if vs:
                bad += 1
                v = vs[0]
                first[f"{v.rule}: {v.type or ''} {' '.join(str(v.message).split())}"] += 1
            rules.update(v.rule for v in vs)
        out[config.name] = {
            "sessions": sessions,
            "lines": lines,
            "sessionsWithViolations": bad,
            "violationsByRule": dict(rules),
            "firstViolationPerSession": dict(first),
        }
        print(f"{config.name}: {sessions} sessions, {bad} with violations {dict(first)}")
    (results / "python-checker.json").write_text(json.dumps(out, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
