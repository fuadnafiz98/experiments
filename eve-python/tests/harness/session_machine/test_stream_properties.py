"""Port of ``harness/session-machine/stream-properties.test.ts``.

Random streams from a seeded mulberry32 generator, as eve's test draws them, so each seed walks
the same stream as it does in eve.
"""

import math
import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypedDict

from eve_python.harness.session_machine.cascade import cascade
from eve_python.harness.session_machine.waiting import announce_waiting
from eve_python.protocol.events.checker import create_stream_checker
from eve_python.protocol.events.json import js_stringify
from eve_python.protocol.projection.fold import copy_view, empty_session_view, fold_line
from eve_python.protocol.projection.selectors import active_turn, open_work
from eve_python.protocol.projection.tables import SessionView
from eve_python.protocol.projection.ui_selectors import activity, idle, waiting

_MASK = 0xFFFFFFFF


def _imul(a: int, b: int) -> int:
    """``Math.imul``, kept unsigned: callers only shift and mask the result."""
    return (a * b) & _MASK


def rng(seed: int) -> Callable[[], float]:
    state = seed & _MASK

    def next() -> float:
        nonlocal state
        state = (state + 0x6D2B79F5) & _MASK
        t = state
        t = _imul(t ^ (t >> 15), t | 1)
        t ^= (t + _imul(t ^ (t >> 7), t | 61)) & _MASK
        return ((t ^ (t >> 14)) & _MASK) / 4294967296

    return next


class Move(TypedDict):
    name: str
    facts: Callable[[], list[dict[str, Any]]]


def f(type: str, data: Mapping[str, Any]) -> dict[str, Any]:
    return {"data": dict(data), "type": type}


def moves(v: SessionView, ids: Callable[[], str]) -> list[Move]:
    out: list[Move] = []
    turn = active_turn(v)

    def open(rows: Mapping[str, dict[str, Any]], *s: str) -> list[dict[str, Any]]:
        return [r for r in rows.values() if r["status"] in s]

    admitted = open(v["deliveries"], "admitted")
    runs = open(v["runs"], "requested", "running")
    calls = open(v["calls"], "requested", "running")
    interactions = open(v["interactions"], "open")
    responses = open(v["responses"], "submitted", "admitted")
    tasks = open(v["tasks"], "running")

    out.append({"facts": lambda: [f("delivery.admitted", {"deliveryId": ids()})], "name": "admit"})
    if turn is None and len(admitted) > 0:
        d = admitted[0]

        def turn_start(d: dict[str, Any] = d) -> list[dict[str, Any]]:
            turn_id = f"turn_{v['session']['turnCount']}"
            latest = v["session"].get("latestTurnId")
            return [
                f(
                    "turn.started",
                    {
                        "cause": {"deliveryId": d["deliveryId"]},
                        "follows": latest,
                        "turnId": turn_id,
                    },
                ),
                f(
                    "delivery.consumed",
                    {"deliveryId": d["deliveryId"], "parts": [], "turnId": turn_id},
                ),
            ]

        out.append({"facts": turn_start, "name": "turn.start"})
    if turn is not None:
        t = turn["turnId"]
        for d in admitted:
            out.append(
                {
                    "facts": lambda d=d: [  # type: ignore[misc]
                        f(
                            "delivery.consumed",
                            {"deliveryId": d["deliveryId"], "parts": [], "turnId": t},
                        )
                    ],
                    "name": "steer",
                }
            )
        if not any("turnId" in r["owner"] and r["owner"]["turnId"] == t for r in runs):
            out.append(
                {
                    "facts": lambda: [
                        f("model.requested", {"owner": {"turnId": t}, "runId": ids()})
                    ],
                    "name": "run.request",
                }
            )
        for o in ["completed", "failed", "cancelled"]:
            out.append(
                {
                    "facts": lambda o=o: [f("turn.settled", {"outcome": o, "turnId": t})],  # type: ignore[misc]
                    "name": f"turn.{o}",
                }
            )
        out.append(
            {
                "facts": lambda: [
                    f(
                        "interaction.opened",
                        {
                            "interactionId": ids(),
                            "request": {"kind": "budget", "prompt": "More?"},
                            "subject": {"turnId": t},
                        },
                    )
                ],
                "name": "ask.budget",
            }
        )
    for r in runs:
        run_id = r["runId"]
        if r["status"] == "requested":
            out.append(
                {
                    "facts": lambda run_id=run_id: [  # type: ignore[misc]
                        f("model.started", {"attempt": 0, "modelId": "m", "runId": run_id})
                    ],
                    "name": "run.start",
                }
            )
        if r["status"] == "running":
            a = r.get("attempt")
            a = 0 if a is None else a
            out.append(
                {
                    "facts": lambda run_id=run_id, a=a: [  # type: ignore[misc]
                        f(
                            "model.retried",
                            {
                                "attempt": a,
                                "error": {"code": "x", "message": "x"},
                                "runId": run_id,
                            },
                        ),
                        f("model.started", {"attempt": a + 1, "modelId": "m", "runId": run_id}),
                    ],
                    "name": "run.retry",
                }
            )
            out.append(
                {
                    "facts": lambda run_id=run_id: [  # type: ignore[misc]
                        f(
                            "call.requested",
                            {
                                "callId": ids(),
                                "capability": {"kind": "tool", "name": "t"},
                                "input": {},
                                "owner": {"runId": run_id},
                            },
                        )
                    ],
                    "name": "call.request",
                }
            )
            out.append(
                {
                    "facts": lambda run_id=run_id: [  # type: ignore[misc]
                        f(
                            "call.requested",
                            {
                                "callId": ids(),
                                "capability": {"kind": "tool", "name": "t"},
                                "input": {},
                                "owner": {"runId": run_id},
                            },
                        )
                        for _ in [0, 1, 2]
                    ],
                    "name": "call.batch",
                }
            )
            out.append(
                {
                    "facts": lambda run_id=run_id: [  # type: ignore[misc]
                        f(
                            "content.completed",
                            {
                                "kind": "text",
                                "partId": ids(),
                                "phase": "reply",
                                "runId": run_id,
                                "value": "hi",
                            },
                        )
                    ],
                    "name": "content",
                }
            )
            for o in ["completed", "abandoned", "failed", "interrupted"]:
                out.append(
                    {
                        "facts": lambda o=o, run_id=run_id: [  # type: ignore[misc]
                            f("model.settled", {"outcome": o, "runId": run_id})
                        ],
                        "name": f"run.{o}",
                    }
                )

    def about_call(i: Mapping[str, Any], call_id: str) -> bool:
        return "callId" in i["subject"] and i["subject"]["callId"] == call_id

    unasked = [
        c
        for c in calls
        if c["status"] == "requested" and not any(about_call(i, c["callId"]) for i in interactions)
    ]
    if len(unasked) > 1:
        out.append(
            {
                "facts": lambda: [
                    f(
                        "interaction.opened",
                        {
                            "interactionId": ids(),
                            "request": {"kind": "approval", "prompt": "Ok?"},
                            "subject": {"callId": c["callId"]},
                        },
                    )
                    for c in unasked
                ],
                "name": "ask.batch",
            }
        )
    for c in calls:
        call_id = c["callId"]
        approval = next((i for i in interactions if about_call(i, call_id)), None)
        if c["status"] == "requested" and approval is None:
            out.append(
                {
                    "facts": lambda call_id=call_id: [  # type: ignore[misc]
                        f(
                            "interaction.opened",
                            {
                                "interactionId": ids(),
                                "request": {"kind": "approval", "prompt": "Ok?"},
                                "subject": {"callId": call_id},
                            },
                        )
                    ],
                    "name": "ask.approval",
                }
            )
        asked = any(
            i.get("origin") is None and about_call(i, call_id) for i in v["interactions"].values()
        )
        if c["status"] == "requested" and not asked:
            out.append(
                {
                    "facts": lambda call_id=call_id: [f("call.started", {"callId": call_id})],  # type: ignore[misc]
                    "name": "call.start",
                }
            )

            def call_task(call_id: str = call_id) -> list[dict[str, Any]]:
                existing = tasks[0] if len(tasks) > 0 else None
                task_id = existing["taskId"] if existing is not None else ids()
                return [
                    *(
                        [
                            f(
                                "task.started",
                                {
                                    "kind": "agent",
                                    "name": "a",
                                    "startedBy": {"callId": call_id},
                                    "taskId": task_id,
                                },
                            )
                        ]
                        if existing is None
                        else []
                    ),
                    f("call.started", {"callId": call_id, "taskId": task_id}),
                ]

            out.append({"facts": call_task, "name": "call.task"})
        if c["status"] == "running":
            for o in ["completed", "failed"]:
                out.append(
                    {
                        "facts": lambda o=o, call_id=call_id: [  # type: ignore[misc]
                            f("call.settled", {"callId": call_id, "outcome": o})
                        ],
                        "name": f"call.{o}",
                    }
                )
            out.append(
                {
                    "facts": lambda call_id=call_id: [  # type: ignore[misc]
                        f(
                            "call.requested",
                            {
                                "callId": ids(),
                                "capability": {"kind": "tool", "name": "nested"},
                                "input": {},
                                "owner": {"callId": call_id},
                            },
                        )
                    ],
                    "name": "call.nested",
                }
            )
            out.append(
                {
                    "facts": lambda call_id=call_id: [  # type: ignore[misc]
                        f(
                            "interaction.opened",
                            {
                                "interactionId": ids(),
                                "origin": {
                                    "interactionId": ids(),
                                    "sessionId": "child",
                                    "call": {"callId": call_id},
                                },
                                "request": {"kind": "question", "prompt": "?"},
                                "subject": {"callId": call_id},
                            },
                        )
                    ],
                    "name": "ask.relayed",
                }
            )
    for i in interactions:

        def answer(i: dict[str, Any] = i) -> list[dict[str, Any]]:
            delivery_id = ids()
            return [
                f("delivery.admitted", {"deliveryId": delivery_id}),
                f(
                    "response.submitted",
                    {
                        "deliveryId": delivery_id,
                        "interactionId": i["interactionId"],
                        "responseId": ids(),
                    },
                ),
            ]

        out.append({"facts": answer, "name": "answer"})
        out.append(
            {
                "facts": lambda i=i: [  # type: ignore[misc]
                    f(
                        "interaction.settled",
                        {"interactionId": i["interactionId"], "outcome": "withdrawn"},
                    )
                ],
                "name": "withdraw",
            }
        )
    for r in responses:
        i = v["interactions"].get(r["interactionId"])
        if r["status"] == "submitted":
            out.append(
                {
                    "facts": lambda r=r: [  # type: ignore[misc]
                        f("response.admitted", {"responseId": r["responseId"]})
                    ],
                    "name": "admit.resp",
                }
            )
        if i is not None and i["status"] == "open":
            for o in ["accepted", "declined"]:

                def decide(
                    o: str = o, r: dict[str, Any] = r, i: dict[str, Any] = i
                ) -> list[dict[str, Any]]:
                    def own(row: Mapping[str, Any]) -> bool:
                        return row["request"]["kind"] == "approval" and row.get("origin") is None

                    batch = (
                        [
                            row
                            for row in interactions
                            if own(row) and row["introducedAt"] == i["introducedAt"]
                        ]
                        if own(i)
                        else [i]
                    )
                    facts = [
                        f("response.settled", {"outcome": "applied", "responseId": r["responseId"]})
                    ]
                    for row in batch:
                        facts.append(
                            f(
                                "interaction.settled",
                                {
                                    **(
                                        {"cause": {"responseId": r["responseId"]}}
                                        if row is i
                                        else {}
                                    ),
                                    "interactionId": row["interactionId"],
                                    "outcome": o,
                                },
                            )
                        )
                        call = (
                            v["calls"].get(row["subject"]["callId"])
                            if "callId" in row["subject"]
                            else None
                        )
                        if call is not None and call["status"] == "requested":
                            facts.append(
                                f(
                                    "call.started",
                                    {
                                        "callId": call["callId"],
                                        "clearedBy": {"interactionId": row["interactionId"]},
                                    },
                                )
                                if o == "accepted"
                                else f(
                                    "call.settled",
                                    {
                                        "callId": call["callId"],
                                        "outcome": "rejected",
                                        "cause": {"interactionId": row["interactionId"]},
                                    },
                                )
                            )
                    facts.append(
                        f("delivery.settled", {"deliveryId": r["deliveryId"], "outcome": "applied"})
                    )
                    return facts

                out.append({"facts": decide, "name": f"decide.{o}"})
    for task in tasks:
        out.append(
            {
                "facts": lambda task=task: [  # type: ignore[misc]
                    f(
                        "interaction.opened",
                        {
                            "interactionId": ids(),
                            "request": {"kind": "question", "prompt": "task?"},
                            "subject": {"taskId": task["taskId"]},
                        },
                    )
                ],
                "name": "ask.task",
            }
        )
    for r in responses:
        if not any(
            "responseId" in i["subject"]
            and i["subject"]["responseId"] == r["responseId"]
            and i["status"] == "open"
            for i in v["interactions"].values()
        ):
            out.append(
                {
                    "facts": lambda r=r: [  # type: ignore[misc]
                        f(
                            "interaction.opened",
                            {
                                "interactionId": ids(),
                                "request": {"kind": "sign-in", "prompt": "sign in"},
                                "subject": {"responseId": r["responseId"]},
                            },
                        )
                    ],
                    "name": "ask.responder-sign-in",
                }
            )
    changes = open(v["changes"], "running")
    if len(changes) == 0:

        def compact_start() -> list[dict[str, Any]]:
            change_id = ids()
            return [
                f(
                    "context.started",
                    {
                        "changeId": change_id,
                        "kind": "compaction",
                        **({"turnId": turn["turnId"]} if turn is not None else {}),
                    },
                ),
                f("model.requested", {"owner": {"changeId": change_id}, "runId": ids()}),
            ]

        out.append({"facts": compact_start, "name": "compact.start"})
    for change in changes:
        for o in ["completed", "failed"]:
            out.append(
                {
                    "facts": lambda change=change, o=o: [  # type: ignore[misc]
                        f(
                            "context.settled",
                            {"changeId": change["changeId"], "kind": change["kind"], "outcome": o},
                        )
                    ],
                    "name": f"compact.{o}",
                }
            )
    for task in tasks:
        out.append(
            {
                "facts": lambda task=task: [  # type: ignore[misc]
                    f("task.ended", {"outcome": "completed", "taskId": task["taskId"]})
                ],
                "name": "task.end",
            }
        )
    if v["session"]["status"] == "open":
        out.append(
            {
                "facts": lambda: [f("session.ended", {"outcome": "completed"})],
                "name": "session.end",
            }
        )
    return out


def answers(view: SessionView) -> dict[str, Any]:
    active = active_turn(view)
    turn_id = None if active is None else active["turnId"]
    waits: Any = None if turn_id is None else waiting(view, turn_id)
    latest = view["session"].get("latestTurnId")
    return {
        "activity": activity(view)["kind"],
        "idle": idle(view),
        "open": [len(rows) for rows in open_work(view, {"session": True}).values()],
        "reply": None if latest is None else (view["turns"].get(latest) or {}).get("reply"),
        "turnId": turn_id,
        "waiting": None
        if waits is None
        else [row["interactionId"] for row in waits["interactions"]]
        if waits["on"] == "interaction"
        else [row["callId"] for row in waits["calls"]]
        if waits["on"] == "work"
        else "session",
    }


def plain(events: Sequence[Mapping[str, Any]]) -> str:
    return js_stringify([{"data": event["data"], "type": event["type"]} for event in events])


def broken_promise(seed: int, cascades: bool = True) -> str | None:
    random = rng(seed)
    n = 0

    def ids() -> str:
        nonlocal n
        id = f"x{n}"
        n += 1
        return id

    complete = empty_session_view()
    operational = empty_session_view()
    checker = create_stream_checker()
    raw: list[dict[str, Any]] = [
        f("session.started", {}),
        f("delivery.admitted", {"deliveryId": ids()}),
    ]
    step = 0
    while step < 120 and complete["session"]["status"] != "ended":
        written = cascade(operational, raw) if cascades else raw
        if cascades and plain(cascade(complete, raw)) != plain(written):
            return "cascade-retention"
        if cascades and plain(cascade(operational, written)) != plain(written):
            return "cascade-idempotent"
        line = {"at": "", "facts": written}
        if len(checker.check(line, complete["position"])) > 0:
            return "checker"
        before = (copy_view(complete), copy_view(operational))
        fold_line(complete, line, complete["position"])
        fold_line(operational, line, operational["position"], retention="operational")
        if js_stringify(answers(complete)) != js_stringify(answers(operational)):
            return "selectors"
        if plain(announce_waiting(before[0], complete)) != plain(
            announce_waiting(before[1], operational)
        ):
            return "announce"
        options = [m for m in moves(complete, ids) if m["name"] != "session.end" or random() < 0.02]
        names = [
            name
            for name in dict.fromkeys(m["name"] for m in options)
            if not name.startswith("turn.") or name == "turn.start" or random() < 0.15
        ]
        name = names[math.floor(random() * len(names))] if len(names) > 0 else options[0]["name"]
        candidates = [m for m in options if m["name"] == name]
        raw = candidates[math.floor(random() * len(candidates))]["facts"]()
        step += 1
    return None


RUNS = int(os.environ.get("EVE_STREAM_PROPERTY_RUNS", "20"))


class TestTheStreamSPromisesOnRandomStreams:
    def test_hold_for_the_writer_the_checker_and_both_retentions(self) -> None:
        broken = [
            f"seed {index + 1}: {finding}"
            for index, finding in enumerate(broken_promise(seed + 1) for seed in range(RUNS))
            if finding is not None
        ]
        assert broken == []

    def test_would_catch_a_writer_that_didn_t_close_what_an_owner_s_end_leaves_open(self) -> None:
        caught = [broken_promise(seed + 1, False) for seed in range(30)]
        assert "checker" in caught
