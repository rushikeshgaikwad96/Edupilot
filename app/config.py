import os
from pathlib import Path

DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
SEGMENTS_FILE = DATA_DIR / "segments.json"
for d in (DATA_DIR, UPLOAD_DIR):
    d.mkdir(parents=True, exist_ok=True)

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")      # tiny/base/small/medium
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto")     # cpu / cuda / auto
EMBED_MODEL = os.getenv("EMBED_MODEL", "BAAI/bge-small-en-v1.5")

# Refuse to answer if best vector cosine similarity is below this. TUNE on your test set.
REFUSE_THRESHOLD = float(os.getenv("REFUSE_THRESHOLD", "0.55"))
SEGMENT_TARGET_SECONDS = 45

LLM_PROVIDER = os.getenv("LLM_PROVIDER", "extractive")   # extractive (free) | anthropic | ollama
LLM_MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5-5")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
