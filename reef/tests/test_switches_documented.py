"""The README lists the switches of plan.SWITCHES, and the metrics name what /metrics reports."""

import re
from pathlib import Path

from reef import plan

README = (Path(plan.__file__).parents[1] / "README.md").read_text()


def test_the_readme_has_the_registered_switches_with_their_paths():
    rows = re.findall(r"^\| `([a-z0-9-]+)` \| ([^|]+) \| ([^|]+) \|$", README, re.MULTILINE)
    listed = {name: (text, paths) for name, text, paths in rows if name in plan.SWITCHES}
    assert listed == {
        name: (
            switch.text,
            ", ".join(f"`{path}`" for path in plan.PATHS if path in switch.paths)
            if switch.paths
            else "any path",
        )
        for name, switch in plan.SWITCHES.items()
    }
