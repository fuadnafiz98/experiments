"""Spike: an eve-shaped turn on the Python Workflow SDK.

One turn = model step -> tool call that needs approval -> parked hook ->
(new process) approval arrives -> tool step -> final model step.

Driven by spike/run.py.
The model is scripted so the spike needs no API key.
"""

from dataclasses import dataclass

from vercel.workflow import BaseHook, Workflows

wf = Workflows()
CALLS: list[str] = []


@dataclass
class Approval(BaseHook):
    approved: bool


@wf.step
async def call_model(history: list[dict]) -> dict:
    CALLS.append("model")
    if not any(m["role"] == "tool" for m in history):
        return {"tool_call": {"name": "delete_task", "input": {"id": "t1"}}}
    return {"text": f"Done: {history[-1]['content']}"}


@wf.step
async def run_tool(name: str, args: dict) -> str:
    CALLS.append("tool")
    return f"{name}({args['id']}) ok"


@wf.workflow
async def turn(session_id: str, message: str) -> str:
    history = [{"role": "user", "content": message}]
    while True:
        out = await call_model(history)
        if "text" in out:
            return out["text"]
        call = out["tool_call"]
        approval = await Approval.wait(token=f"{session_id}:approve")
        result = await run_tool(call["name"], call["input"]) if approval.approved else "denied"
        history += [{"role": "assistant", "tool_call": call}, {"role": "tool", "content": result}]

