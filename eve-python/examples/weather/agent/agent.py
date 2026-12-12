"""Runtime settings for the weather agent. Any provider:model works, for example
anthropic:<model>, openai:<model> or ollama:<model>. EVE_MODEL overrides it."""

import os

NAME = "weather"
MODEL = os.environ.get("EVE_MODEL", "openai:gpt-5-mini")
IDEMPOTENT = ["get_weather"]
