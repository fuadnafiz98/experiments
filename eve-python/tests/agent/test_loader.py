from pathlib import Path

import pytest

from eve_python.agent.loader import AgentLoadError, load_agent, resolve_model
from eve_python.testing import ScriptedModel

EXAMPLE = Path(__file__).parents[2] / "examples" / "weather"


def test_loads_weather_example():
    a = load_agent(EXAMPLE, model=ScriptedModel(["x"]))
    assert a.name == "weather"
    assert "weather" in a.instructions
    assert [t.name for t in a.tools] == ["get_weather"]
    assert a.idempotent == {"get_weather"}


def test_model_needs_a_provider():
    with pytest.raises(AgentLoadError, match="provider"):
        resolve_model("claude-sonnet")
    with pytest.raises(AgentLoadError, match="Gateway"):
        resolve_model("gateway:x")


def test_ollama_model():
    m = resolve_model("ollama:llama3.1")
    assert m.id == "llama3.1"
