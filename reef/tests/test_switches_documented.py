"""The README lists the switches of plan.SWITCHES, and the metrics name what /metrics reports."""

import re
from pathlib import Path

from reef import plan

ROOT = Path(plan.__file__).parents[1]
README = (ROOT / "README.md").read_text()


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


def test_compose_passes_on_every_setting_of_the_readme():
    """One that compose.yaml leaves out has no effect in a container, and nothing says so."""
    settings = README.split("\n### Settings\n")[1].split("\n### ")[0]
    documented = set(re.findall(r"^\| `(REEF_\w+)`", settings, re.MULTILINE))
    compose = (ROOT / "compose.yaml").read_text()
    passed_on = set(re.findall(r"^      (REEF_\w+):", compose, re.MULTILINE))
    assert documented - passed_on == {"REEF_DB", "REEF_KEYS_FILE", "REEF_ACCESS_FILE"}
