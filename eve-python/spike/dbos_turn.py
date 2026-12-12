"""Spike: an eve-shaped turn on DBOS (MIT, Postgres or SQLite, no server).

One turn = model step -> tool call that needs approval -> parked wait ->
(new process) approval arrives -> tool step -> final model step.
Session events go to a durable stream, as eve's session event stream does.
The model is scripted so the spike needs no API key.

    python -m spike.dbos_turn start               # parks on approval; kill -9 it
    python -m spike.dbos_turn approve <workflow>  # new process resumes and finishes
"""

import os
import sys
import time

from dbos import DBOS

DB = os.path.join(os.path.dirname(__file__), "..", ".data", "dbos.sqlite")
CALLS: list[str] = []


@DBOS.step()
def call_model(history: list[dict]) -> dict:
    CALLS.append("model")
    if not any(m["role"] == "tool" for m in history):
        return {"tool_call": {"name": "delete_task", "input": {"id": "t1"}}}
    return {"text": f"Done: {history[-1]['content']}"}


@DBOS.step()
def run_tool(name: str, args: dict) -> str:
    CALLS.append("tool")
    return f"{name}({args['id']}) ok"


def emit(event: dict) -> None:
    DBOS.write_stream("session", event)


@DBOS.workflow()
def turn(message: str) -> str:
    emit({"type": "turn.started", "message": message})
    history = [{"role": "user", "content": message}]
    while True:
        out = call_model(history)
        if "text" in out:
            emit({"type": "turn.completed", "text": out["text"]})
            return out["text"]
        call = out["tool_call"]
        emit({"type": "approval.requested", "tool": call["name"]})
        approved = DBOS.recv("approval", timeout_seconds=7 * 24 * 3600)
        emit({"type": "approval.answered", "approved": approved})
        result = run_tool(call["name"], call["input"]) if approved else "denied"
        history += [{"role": "assistant", "tool_call": call}, {"role": "tool", "content": result}]


def main() -> None:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    DBOS(config={"name": "eve-spike", "system_database_url": f"sqlite:///{DB}"})
    DBOS.launch()
    if sys.argv[1] == "start":
        handle = DBOS.start_workflow(turn, "delete task t1")
        print("workflow", handle.get_workflow_id(), flush=True)
        while "model" not in CALLS:
            time.sleep(0.1)
        time.sleep(0.5)
        print("parked; steps run in this process:", CALLS, flush=True)
        os.kill(os.getpid(), 9)  # crash without any cleanup
    else:
        wid = sys.argv[2]
        DBOS.send(wid, True, topic="approval")
        print("result:", DBOS.retrieve_workflow(wid).get_result())
        print("steps run in this process:", CALLS)
        print("session stream:", [e["type"] for e in DBOS.read_stream(wid, "session")])
        DBOS.destroy()


if __name__ == "__main__":
    main()
