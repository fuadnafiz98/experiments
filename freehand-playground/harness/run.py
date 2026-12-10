"""A bounded web adapter for the upstream Freehand runtime."""

from __future__ import annotations

import difflib
import json
import os
import shutil
import signal
import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from freehand.runtime.agent import Agent, Cancelled, VERSION

ROOT = Path(__file__).resolve().parent
OPTIONS = json.loads((ROOT / "options.json").read_text(encoding="utf-8"))


def emit(event: str, **fields: object) -> None:
    print(json.dumps({"type": event, **fields}, ensure_ascii=True), flush=True)


class ScenarioAgent(Agent):
    """Use a deterministic model in offline mode while keeping Freehand's tool loop."""

    def __init__(self, path: Path, task: str, live: bool) -> None:
        super().__init__(path)
        self.task = task
        self.live = live
        self.commands = iter(OPTIONS["tasks"][task]["commands"])

    def call_model(self) -> dict:
        if self.live:
            return super().call_model()
        command = next(self.commands, None)
        response: dict = {"role": "assistant", "content": ""}
        if command:
            response["tool_calls"] = [{
                "id": f"example-{self.meta['turn']}",
                "type": "function",
                "function": {"name": "bash", "arguments": json.dumps({"command": command, "timeout_s": 5})},
            }]
        else:
            outputs = [item["content"] for item in self.items if item.get("role") == "tool"]
            tests_passed = any("Ran 3 tests" in item and "[exit 0," in item for item in outputs)
            if self.task == "inspect":
                response["content"] = "The slug function lowercases words and replaces spaces with hyphens. The tests also expect it to collapse punctuation and repeated spaces."
            elif self.task == "test":
                response["content"] = "All three tests passed." if tests_passed else "The tests found two failures. The function leaves punctuation in place and preserves repeated separators."
            else:
                response["content"] = "The initial run found two failures. After applying the sample fix, all three tests passed." if tests_passed else "The tests still report a failure after the sample fix."
        return {"output": response, "status": "completed", "usage": {}}


def run(task: str, model: str) -> None:
    scenario = OPTIONS["tasks"][task]
    live = model != "offline"
    is_ollama = model.startswith("ollama:")
    api_base = os.environ.get("FREEHAND_OLLAMA_API_BASE") if is_ollama else "https://openrouter.ai/api/v1"
    if is_ollama:
        if not api_base or model == "ollama:":
            raise ValueError("The selected Ollama model is unavailable.")
    elif live and (model not in OPTIONS["models"] or not os.environ.get("FREEHAND_OPENROUTER_API_KEY")):
        raise ValueError("The selected OpenRouter model is unavailable.")

    with tempfile.TemporaryDirectory(prefix="freehand-playground-") as directory:
        root = Path(directory)
        project = root / "project"
        session = root / "session"
        shutil.copytree(ROOT / "sample", project, ignore=shutil.ignore_patterns("__pycache__"))
        session.mkdir()
        original = (project / "slug.py").read_text(encoding="utf-8")
        commands = set(scenario["commands"])
        config = {
            "provider": "openai-chat", "api_base": api_base,
            "model": model.removeprefix("ollama:") if live else "offline-scenario",
            "api_key_env": "FREEHAND_OLLAMA_UNUSED_KEY" if is_ollama else "FREEHAND_OPENROUTER_API_KEY",
            "workdir": str(project), "max_turns": 8, "max_output_tokens": 1000, "bash_timeout_s": 5,
            "request_max_retries": 0, "stream_max_retries": 0, "tool_output_max_chars": 6000,
            "request_extra": {} if is_ollama else {"provider": {"require_parameters": True,
                "max_price": {"prompt": "0", "completion": "0", "request": "0"}}},
        }
        (session / "config.json").write_text(json.dumps(config), encoding="utf-8")
        prompt = files("freehand").joinpath("prompt.md").read_text(encoding="utf-8")
        allowed_commands = "\n".join(f"- {command}" for command in sorted(commands))
        (session / "prompt.md").write_text(
            prompt + "\n\nYou are running a web playground with these exact permitted commands:\n"
            + allowed_commands + "\nUse each command as written. Do not combine commands. Report the actual results.",
            encoding="utf-8",
        )
        agent = ScenarioAgent(session, task, live)
        agent.log_to_stderr = False
        agent.pre_bash_hook = lambda command: None if command in commands else "command is outside the sample project allowlist"
        signal.signal(signal.SIGTERM, lambda *_: agent.cancel())

        def observe(kind: str, data: dict) -> None:
            if kind == "model_call":
                emit("model_call", turn=data["turn"])
            elif kind == "tool_start":
                emit("command", command=str(data["args"].get("command", ""))[:200])
            elif kind == "tool_end":
                emit("output", text=str(data["result"]).replace(str(project) + "/", "")[:6500])
            elif kind == "text":
                emit("delta", text=str(data.get("text", "")))

        agent.observer = observe
        agent.start()
        emit("start", version=VERSION, model=model)
        try:
            status, reply = agent.submit(scenario["prompt"], clear_cancel=False)
        except Cancelled:
            emit("error", text="Run stopped.")
            return
        if status not in {"done", "replied"}:
            if is_ollama:
                emit("error", text="Ollama did not complete the run. Check that the selected model supports tools.")
            elif live:
                emit("error", text="The run did not finish. Free OpenRouter models can be rate-limited.")
            else:
                emit("error", text="The offline scenario did not finish.")
            return
        updated = (project / "slug.py").read_text(encoding="utf-8")
        diff = "".join(difflib.unified_diff(
            original.splitlines(keepends=True), updated.splitlines(keepends=True),
            fromfile="before/slug.py", tofile="after/slug.py",
        ))
        emit("finish", text=reply[:12000], diff=diff, files=[{
            "name": name, "contents": (project / name).read_text(encoding="utf-8"),
        } for name in ("slug.py", "tests/test_slug.py")], modelCalls=agent.meta["turn"], bashCalls=agent.meta["bash_calls"])


if __name__ == "__main__":
    try:
        request = json.loads(sys.stdin.readline())
        run(request["task"], request["model"])
    except Exception:
        emit("error", text="Freehand could not start or complete this run.")
        sys.exit(1)
