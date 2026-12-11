"""Runtime settings.

Everything runs on this machine: Ollama serves the chat and embedding models, cognee
keeps its relational data in SQLite, its vectors in LanceDB and its graph in Ladybug,
and Graphiti keeps the timeline graph in an embedded FalkorDB. All data lives under
BRAIN_DATA_DIR.

cognee reads its configuration from environment variables when it is first imported,
so `apply_environment()` must run before any `import cognee`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(Path(__file__).resolve().parents[1] / ".env")


def _bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    ollama_url: str = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
    chat_model: str = os.environ.get("CHAT_MODEL", "llama3.1:8b")
    embedding_model: str = os.environ.get("EMBEDDING_MODEL", "nomic-embed-text:latest")
    embedding_dimensions: int = int(os.environ.get("EMBEDDING_DIMENSIONS", "768"))
    embedding_tokenizer: str = os.environ.get("EMBEDDING_TOKENIZER", "nomic-ai/nomic-embed-text-v1.5")
    context_window: int = int(os.environ.get("OLLAMA_CONTEXT_WINDOW", "16384"))
    data_dir: Path = Path(os.environ.get("BRAIN_DATA_DIR", str(ROOT / "backend" / ".brain"))).resolve()
    corpus_dir: Path = Path(os.environ.get("BRAIN_CORPUS_DIR", str(ROOT / "corpus"))).resolve()
    ontology_file: Path = Path(os.environ.get("BRAIN_ONTOLOGY_FILE", str(ROOT / "ontology" / "materials.ttl"))).resolve()
    show_withheld_sources: bool = _bool("SHOW_WITHHELD_SOURCES", True)
    allow_cypher: bool = _bool("ALLOW_CYPHER_QUERY", True)
    agent_max_steps: int = int(os.environ.get("AGENT_MAX_STEPS", "4"))
    web_dist: Path = ROOT / "apps" / "web" / "dist"
    root: Path = ROOT
    # Ask the experts: one LanceDB table per person. A folder by default; an s3:// URI
    # (S3, MinIO, R2) keeps the minds on object storage instead.
    minds_uri_env: str = os.environ.get("MINDS_URI", "")
    minds_cache_size: int = int(os.environ.get("MINDS_CACHE_SIZE", "64"))
    minds_embedding_model: str = os.environ.get("MINDS_EMBEDDING_MODEL", os.environ.get("EMBEDDING_MODEL", "nomic-embed-text:latest"))
    admin_email: str = "brain-admin@northvale.example"
    extra: dict = field(default_factory=dict)

    @property
    def minds_uri(self) -> str:
        return self.minds_uri_env or str(self.data_dir / "minds")

    @property
    def openai_base_url(self) -> str:
        return f"{self.ollama_url}/v1"


settings = Settings()


def apply_environment() -> None:
    """Point cognee at local Ollama, LanceDB, Ladybug and SQLite under the data dir."""
    s = settings
    s.data_dir.mkdir(parents=True, exist_ok=True)
    env = {
        # Chat model through litellm's native Ollama chat provider.
        "LLM_PROVIDER": "ollama",
        "LLM_MODEL": f"ollama_chat/{s.chat_model}",
        "LLM_ENDPOINT": s.ollama_url,
        "LLM_API_KEY": "ollama",
        "LLM_MAX_COMPLETION_TOKENS": "4096",
        # Embeddings through Ollama's embed endpoint.
        "EMBEDDING_PROVIDER": "ollama",
        "EMBEDDING_MODEL": s.embedding_model,
        "EMBEDDING_ENDPOINT": f"{s.ollama_url}/api/embed",
        "EMBEDDING_DIMENSIONS": str(s.embedding_dimensions),
        "HUGGINGFACE_TOKENIZER": s.embedding_tokenizer,
        # Local stores. LanceDB and Ladybug are cognee's defaults; stated here so the
        # choice is visible. With access control on, every dataset gets its own
        # LanceDB and Ladybug database files.
        "VECTOR_DB_PROVIDER": "lancedb",
        "GRAPH_DATABASE_PROVIDER": "ladybug",
        # One process owns each Ladybug file. In cognee's subprocess mode an idle worker can keep a
        # dataset's file lock, and Cypher search then fails with "Could not set lock on file".
        "GRAPH_DATABASE_SUBPROCESS_ENABLED": "false",
        "DB_PROVIDER": "sqlite",
        "DATA_ROOT_DIRECTORY": str(s.data_dir / "cognee-data"),
        "SYSTEM_ROOT_DIRECTORY": str(s.data_dir / "cognee-system"),
        # Permissions: one tenant, roles, per-dataset read grants.
        "ENABLE_BACKEND_ACCESS_CONTROL": "true",
        "REQUIRE_AUTHENTICATION": "false",
        "ALLOW_CYPHER_QUERY": "true" if s.allow_cypher else "false",
        # Keep everything on this machine.
        "TELEMETRY_DISABLED": "1",
        "GRAPHITI_TELEMETRY_ENABLED": "false",
        "POSTHOG_DISABLED": "1",
        "AUTO_FEEDBACK": "false",
        "CACHING": "true",
        "CACHE_BACKEND": "sqlite",
    }
    for key, value in env.items():
        os.environ.setdefault(key, value)
    # Leftover cloud credentials make cognee read inputs through S3.
    if not _bool("BRAIN_USE_S3", False):
        os.environ.pop("AWS_ACCESS_KEY_ID", None)
        os.environ.pop("AWS_SECRET_ACCESS_KEY", None)
