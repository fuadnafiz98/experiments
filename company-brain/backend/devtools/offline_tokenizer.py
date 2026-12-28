"""Seed a Hugging Face cache with a word-level tokenizer for offline checks.

cognee counts tokens with the embedding model's Hugging Face tokenizer, which it
downloads on first use. Automated checks in a sandbox without Hugging Face access call
this script, then set HF_HUB_OFFLINE=1 and HUGGINGFACE_TOKENIZER=local/offline-words.
"""

import json
import sys
from pathlib import Path

from tokenizers import Tokenizer, models, pre_tokenizers

REPO = "local/offline-words"
REVISION = "0" * 40


def seed(hf_home: Path) -> Path:
    snap = hf_home / "hub" / f"models--{REPO.replace('/', '--')}" / "snapshots" / REVISION
    snap.mkdir(parents=True, exist_ok=True)
    tok = Tokenizer(models.WordLevel(vocab={"[UNK]": 0}, unk_token="[UNK]"))
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.save(str(snap / "tokenizer.json"))
    (snap / "tokenizer_config.json").write_text(json.dumps({"model_max_length": 8192}))
    refs = snap.parent.parent / "refs"
    refs.mkdir(exist_ok=True)
    (refs / "main").write_text(REVISION)
    return snap


if __name__ == "__main__":
    print(seed(Path(sys.argv[1])))
