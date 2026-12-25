"""Comments are allowed only for an upstream fix, with a URL, or as a directive that a tool reads.

Docstrings and Lean's documentation comments are not comments here.

A run of whole lines of comment counts as one comment. Everything else that a reader needs belongs
into a name or a docstring.
"""

import io
import re
import subprocess
import tokenize
from itertools import groupby
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
KINDS = {
    "python": ("*.py",),
    "shell": ("*.sh",),
    "yaml": ("*.yaml", "*.yml", ":/.github/workflows/reef.yml"),
    "toml": ("*.toml",),
    "docker": ("Dockerfile", "*/Dockerfile", "*.dockerfile"),
    "javascript": ("*.js", "*.mjs"),
    "lean": ("*.lean",),
    "tla": ("*.tla", "*.cfg"),
}

_CODES = r"(: ?[A-Z]+\d+(, ?[A-Z]+\d+)*)?"
_DIRECTIVES = {
    "python": rf"noqa{_CODES}|ruff: ?noqa{_CODES}|type: ?ignore(\[[\w, -]+\])?|fmt: ?(off|on|skip)"
    r"|pragma: no cover|-\*- coding: [\w-]+ -\*-",
    "shell": r"shellcheck [a-z-]+=\S+",
    "yaml": r"yaml-language-server: \S+",
    "toml": r":schema \S+",
    "docker": r"(syntax|escape|check)=\S+",
    "javascript": r"eslint-disable(-next-line|-line)?( [\w/, -]+)?|@ts-(check|ignore|expect-error)",
    "lean": r"(?!)",
    "tla": r"(?!)",
}
_QUOTED = {
    "shell": r"""\\.|'[^']*'|"(?:\\.|[^"\\])*"|<<-?\s*(['"]?)(?P<end>\w+)\1[^\n]*\n.*?\n\s*(?P=end)(?=\n|$)""",
    "yaml": r"""(?<![^\s\[{,:])(?:'[^'\n]*'|"(?:\\.|[^"\\])*")""",
    "toml": r"""'''.*?'''|\"\"\".*?\"\"\"|'[^'\n]*'|"(?:\\.|[^"\\\n])*\"""",
    "docker": r"(?!)",
    "javascript": r"""'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|`(?:\\.|[^`\\])*`""",
    "lean": r""""(?:\\.|[^"\\])*"|/-[-!].*?-/""",
    "tla": r""""(?:\\.|[^"\\\n])*\"""",
}
_COMMENT = {
    "shell": r"(?<![^\s;&|()])(?P<comment>\#[^\n]*)",
    "yaml": r"(?<!\S)(?P<comment>\#[^\n]*)",
    "toml": r"(?P<comment>\#[^\n]*)",
    "docker": r"(?m:^)[ \t]*(?P<comment>\#[^\n]*)",
    "javascript": r"(?P<comment>//[^\n]*|/\*.*?\*/)",
    "lean": r"(?P<comment>--[^\n]*|/-.*?-/)",
    "tla": r"(?P<comment>\\\*[^\n]*|\(\*.*?\*\))",
}
_MARKS = re.compile(r"^(\#|//|/\*+|--|/-|\\\*|\(\*+)|(\*+/|-/|\*+\))$")


def comments(kind, text):
    """(line number, text, whether it is alone on its line) of every comment."""
    lines = text.splitlines()
    if kind == "python":
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                row, column = token.start
                yield row, token.string, not lines[row - 1][:column].strip()
        return
    pattern = re.compile(rf"{_QUOTED[kind]}|{_COMMENT[kind]}", re.DOTALL)
    for match in pattern.finditer(text):
        if match["comment"] is not None:
            start = match.start("comment")
            row = text.count("\n", 0, start) + 1
            yield row, match["comment"], not text[text.rfind("\n", 0, start) + 1 : start].strip()


def refused(kind, text):
    """(first line number, text) of every comment that the rule does not allow."""
    kept = []
    for row, comment, alone in comments(kind, text):
        body = _MARKS.sub("", comment).strip()
        shebang = row == 1 and comment.startswith("#!")
        if not shebang and not re.fullmatch(_DIRECTIVES[kind], body):
            kept.append((row, body, alone))
    runs = groupby(enumerate(kept), key=lambda one: (one[1][0] - one[0], one[1][2] or -one[1][0]))
    for _, run in runs:
        run = [one for _, one in run]
        body = " ".join(line for _, line, _ in run)
        if not re.search(r"https?://\S", body) and not body.startswith("Upstream fix: "):
            yield run[0][0], body


@pytest.mark.parametrize("kind", KINDS)
def test_files_have_no_other_comments(kind):
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *KINDS[kind]],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if listed.returncode:
        pytest.skip("not a git checkout")
    names = [name for name in listed.stdout.split("\0") if name]
    found = [
        f"{name}:{row}: {comment}"
        for name in names
        if (path := ROOT / name).is_file()
        for row, comment in refused(kind, path.read_text())
    ]
    assert names
    assert found == []


@pytest.mark.parametrize(
    ("kind", "text", "rows"),
    [
        ("python", "#!/usr/bin/env python\nimport os  # noqa: F401\n", []),
        ("python", "import os  # noqa: F401 - because\n", [1]),
        ("python", "x = '# text'  # more\n", [1]),
        ("python", "# Upstream fix: a parser fails\n# on this.\nx = 1  # one\ny = 2  # two\n", [3, 4]),
        ("python", "# See\n# https://example.com/issue\nx = 1\n\n# Upstream\ny = 2\n", [5]),
        ("shell", "#!/bin/sh\necho \"$# # a\" ${x#y} a#b '\n# c' # d\n", [3]),
        ("shell", "cat <<'EOF'\n# text\nEOF\n# shellcheck disable=SC2086\ntrue # e\n", [5]),
        ("yaml", 'a: "# b" # c\nd: e#f\ng: don\'t # h\n', [1, 3]),
        ("toml", 'a = "\\"# b" # c\nd = """\n# e\n"""\n', [1]),
        ("javascript", "let a = 'http://x'; // b\n/* c\nd */\n// @ts-check\nlet e = `//`\n", [1, 2]),
        ("lean", '/-- text -/\ndef a := "-- b" -- c\n/- d -/\n/-! e -/\n', [2, 3]),
        ("tla", "a == 1 \\* b\n(* c\n*)\nd == <<1, 2>>\n", [1, 2]),
        ("docker", "# syntax=docker/dockerfile:1\nRUN echo '# a' \\\n  # b\n  && true # c\n", [3]),
    ],
)
def test_the_rule_on_samples(kind, text, rows):
    assert [row for row, _ in refused(kind, text)] == rows
