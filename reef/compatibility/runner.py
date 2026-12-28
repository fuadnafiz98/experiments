"""Replay the recorded cases against Reef: python -m compatibility.runner [--allow-pending] [id ...].

Each case gets its own server in this process on an empty temporary database. The exit status is 1 when
the result of a case is not the recorded classification, also when a gap has been closed.
"""

import argparse
import base64
import json
import logging
import os
import re
import sys
import tempfile
import time
from contextlib import nullcontext
from pathlib import Path
from typing import NamedTuple
from unittest import mock

from fastapi.testclient import TestClient

from reef.api import create_app

from . import model_endpoint, sdk
from .record import load_manifest

ADMIN_KEY = "compatibility-admin"
WAIT_SECONDS = 20
ABSENT = object()


class Outcome(NamedTuple):
    case: dict
    result: str
    problems: list[str]

    @property
    def agrees(self):
        return self.result == self.case["classification"]


def look_up(value, path):
    """The part of a JSON value at a dotted path; `*` collects the rest of the path from every element."""
    if not path:
        return value
    step, _, rest = path.partition(".")
    if step == "*":
        return [look_up(item, rest) for item in value] if isinstance(value, list) else ABSENT
    if isinstance(value, list) and step.isdecimal() and int(step) < len(value):
        return look_up(value[int(step)], rest)
    if isinstance(value, dict) and step in value:
        return look_up(value[step], rest)
    return ABSENT


def is_close(found, wanted):
    if isinstance(wanted, list):
        return (
            isinstance(found, list) and len(found) == len(wanted) and all(map(is_close, found, wanted))
        )
    return isinstance(found, int | float) and abs(found - wanted) <= 1e-3 * max(1, abs(wanted))


def is_absent(found, wanted):
    missing = all(item is ABSENT for item in found) if isinstance(found, list) else found is ABSENT
    return missing is wanted


CHECKS = {
    "equals": lambda found, wanted: type(found) is type(wanted) and found == wanted,
    "differs": lambda found, wanted: found is not ABSENT and found != wanted,
    "close": is_close,
    "contains": lambda found, wanted: isinstance(found, str | list) and wanted in found,
    "matches": lambda found, wanted: isinstance(found, str) and bool(re.search(wanted, found)),
    "at_least": lambda found, wanted: isinstance(found, int | float) and found >= wanted,
    "at_most": lambda found, wanted: isinstance(found, int | float) and found <= wanted,
    "length": lambda found, wanted: isinstance(found, list | str) and len(found) == wanted,
    "absent": is_absent,
}


def failures(answer, expectation):
    """Describe every part of an answer that does not meet an expectation."""
    problems = []
    if "status" in expectation and answer["status"] != expectation["status"]:
        problems.append(
            f"status {answer['status']}, not {expectation['status']}: {answer['body']!r:.300}"
        )
    for part in ("headers", "body", "requests"):
        for path, check, wanted in expectation.get(part, []):
            found = look_up(answer[part], path)
            if not CHECKS[check](found, wanted):
                shown = "nothing" if found is ABSENT else f"{found!r:.300}"
                problems.append(f"{part} {path or '(whole)'}: {shown}, not {check} {wanted!r:.300}")
    return problems


def expanded(value, number=None):
    """Write out the short forms of a recorded body.

    {"$repeat": [text or list, count]} repeats, {"$rows": [count, row]} gives rows numbered from 1,
    in which "$n" stands for the number. {"$fields": [prefix, count, value]} gives an object with numbered
    names.
    """
    if isinstance(value, dict):
        if value.keys() == {"$repeat"}:
            part, count = value["$repeat"]
            return expanded(part, number) * count
        if value.keys() == {"$rows"}:
            count, row = value["$rows"]
            return [expanded(row, each) for each in range(1, count + 1)]
        if value.keys() == {"$fields"}:
            prefix, count, item = value["$fields"]
            return {f"{prefix}{each}": expanded(item, number) for each in range(1, count + 1)}
        return {name: expanded(item, number) for name, item in value.items()}
    if isinstance(value, list):
        return [expanded(item, number) for item in value]
    return number if value == "$n" and number is not None else value


def filled_in(text, saved):
    """Replace every ${name} by the value saved from an earlier answer of the case."""
    return re.sub(r"\$\{(\w+)\}", lambda match: str(saved[match[1]]), text)


def send(client, step, saved, received):
    """Send the request of one step; return its status, headers and decoded body.

    A step with `sdk` calls the official SDK, and one with `model_requests` returns what the model
    endpoint has received.
    """
    if "model_requests" in step:
        return {"status": 200, "headers": {}, "body": received}
    key = step.get("role", ADMIN_KEY)
    if "sdk" in step:
        return sdk.call(client, key, expanded(step), saved)
    headers = {"Authorization": f"Bearer {key}", **step.get("headers", {})}
    if "body" in step:
        headers = {"Content-Type": "application/json", **headers}
        content = step["body"] if isinstance(step["body"], str) else json.dumps(expanded(step["body"]))
        content = filled_in(content, saved)
    else:
        content = None
    response = client.request(
        step["method"], filled_in(step["path"], saved), headers=headers, content=content
    )
    try:
        body = response.json()
    except ValueError:
        body = response.text
    return {"status": response.status_code, "headers": dict(response.headers), "body": body}


def answer_of(client, step, saved, received):
    """The answer to a step; a step marked `wait` is repeated until `expect` holds or time is up."""
    give_up = time.monotonic() + WAIT_SECONDS
    answer = send(client, step, saved, received)
    while step.get("wait") and failures(answer, step["expect"]) and time.monotonic() < give_up:
        time.sleep(0.02)
        answer = send(client, step, saved, received)
    return answer


def environment(case, folder, model_address):
    """The REEF_ variables of a case, with files for its key roles and encryption key names."""
    variables = dict(case.get("environment", {}))
    if model_address:
        variables["REEF_EMBED_URL"] = variables["REEF_RERANK_URL"] = model_address
    if "roles" in case:
        grants = [
            {"key": name, "prefix": "", "permissions": given} for name, given in case["roles"].items()
        ]
        variables["REEF_ACCESS_FILE"] = str(folder / "access.json")
        (folder / "access.json").write_text(json.dumps(grants))
    if "encryption_key_names" in case:
        keys = {name: base64.b64encode(os.urandom(32)).decode() for name in case["encryption_key_names"]}
        variables["REEF_KEYS_FILE"] = str(folder / "encryption.json")
        (folder / "encryption.json").write_text(json.dumps(keys))
    return variables


def replay(client, steps, received):
    """Send every step; return the failures of `expect`, `documented` and `observed`.

    A step with `repeat` is sent so many times, with "${n}" for the number in its path.
    """
    problems = {"expect": [], "documented": [], "observed": []}
    saved = {}
    sent = ((n, step, each) for n, step in enumerate(steps, 1) for each in range(step.get("repeat", 1)))
    for number, step, each in sent:
        saved["n"] = each + 1
        answer = answer_of(client, step, saved, received)
        for kind, found in problems.items():
            found += [f"step {number}: {text}" for text in failures(answer, step.get(kind, {}))]
        saved |= {name: look_up(answer["body"], path) for name, path in step.get("save", {}).items()}
    return problems


def run_case(case):
    """Replay one case and classify it.

    The result is `done` when every documented answer came, the recorded gap when Reef still answers
    as observed, and `changed` when it does neither.
    """
    inherited = {name: value for name, value in os.environ.items() if not name.startswith("REEF_")}
    endpoint = (
        model_endpoint.running(**case["model_endpoint"])
        if "model_endpoint" in case
        else nullcontext((None, []))
    )
    with tempfile.TemporaryDirectory() as folder, endpoint as (model_address, received):
        folder = Path(folder)
        variables = inherited | environment(case, folder, model_address)
        with mock.patch.dict(os.environ, variables, clear=True):
            app = create_app(folder / "reef.sqlite3", ADMIN_KEY)
            with TestClient(app, raise_server_exceptions=False) as client:
                problems = replay(client, case["steps"], received)
    if problems["expect"]:
        return Outcome(case, "changed", problems["expect"])
    if not problems["documented"]:
        return Outcome(case, "done", [])
    if not problems["observed"]:
        return Outcome(case, case["classification"], [])
    return Outcome(case, "changed", problems["documented"] + problems["observed"])


def explain(outcome):
    """One paragraph for a case whose result is not the recorded classification."""
    case = outcome.case
    head = f"{case['id']} ({case['title']}) is recorded as {case['classification']}"
    if outcome.result == "done":
        return f"{head} but now answers as documented: update the case and docs/API-MAP.md"
    return "\n  ".join([f"{head} but answers differently", *outcome.problems, case["url"]])


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("ids", nargs="*", help="replay only these cases")
    parser.add_argument(
        "--allow-pending",
        action="store_true",
        help="tolerate failures of the cases that the manifest lists as expected after round 1",
    )
    options = parser.parse_args(arguments)
    cases, pending = load_manifest()
    if unknown := set(options.ids) - {case["id"] for case in cases}:
        parser.error(f"no such case: {', '.join(sorted(unknown))}")
    logging.disable()
    failed = tolerated = 0
    chosen = [case for case in cases if not options.ids or case["id"] in options.ids]
    for case in chosen:
        outcome = run_case(case)
        if outcome.agrees:
            continue
        if options.allow_pending and case["id"] in pending:
            tolerated += 1
            print(f"pending: {explain(outcome)}")
        else:
            failed += 1
            print(explain(outcome))
    print(f"{len(chosen)} cases, {failed} not as recorded, {tolerated} pending")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
