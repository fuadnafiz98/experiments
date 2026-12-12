"""Context key names shared by modules that cannot import each other.

Port of ``context/key-names.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Final

BUNDLE_CONTEXT_KEY_NAME: Final = "eve.bundle"
CHANNEL_CONTEXT_KEY_NAME: Final = "eve.channel"
SESSION_AGENT_CONTEXT_KEY_NAME: Final = "eve.sessionAgent"
SESSION_CALLBACK_CONTEXT_KEY_NAME: Final = "eve.sessionCallback"
EARLIER_REMOTE_CALLER_CONTEXT_KEY_NAME: Final = "eve.earlierRemoteCaller"
STUB_CONTEXT_KEY: Final = "eve.toolStubs"
ROOT_RUNTIME_AGENT_NODE_ID: Final = "__root__"
