"""Speech-to-text with timestamps (local faster-whisper, optional Groq Whisper fallback)."""
import mimetypes
import os
from pathlib import Path
import httpx
from . import envfile
from .config import WHISPER_MODEL, WHISPER_DEVICE, SEGMENT_TARGET_SECONDS

envfile.load()

_model = None
GROQ_MAX_BYTES = 25 * 1024 * 1024
GROQ_ASR_URL = "https://api.groq.com/openai/v1/audio/transcriptions"


class _MissingLocalWhisper(RuntimeError):
    """Raised when faster-whisper is not installed in the current environment."""


def _get_model():
    global _model
    if _model is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise _MissingLocalWhisper(
                "Audio/video transcription requires faster-whisper or GROQ_API_KEY. "
                "Please upload a PDF or PPTX instead."
            ) from exc
        compute = "float16" if WHISPER_DEVICE == "cuda" else "int8"
        _model = WhisperModel(WHISPER_MODEL, device=WHISPER_DEVICE, compute_type=compute)
    return _model


def _transcribe_local(path, glossary_prompt=None):
    model = _get_model()
    segs, _info = model.transcribe(
        str(path), vad_filter=True, initial_prompt=glossary_prompt, language="en"
    )
    return [{"start": s.start, "end": s.end, "text": s.text.strip()} for s in segs]


def _groq_key():
    return os.getenv("GROQ_API_KEY", "").strip().strip('"').strip("'")


def _transcribe_groq(path, glossary_prompt=None):
    key = _groq_key()
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set for cloud transcription.")
    p = Path(path)
    if p.stat().st_size > GROQ_MAX_BYTES:
        raise RuntimeError(
            "File exceeds Groq's 25 MB free transcription limit. Compress it under 25 MB or upload a PDF/PPTX."
        )
    model = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo").strip() or "whisper-large-v3-turbo"
    data = {
        "model": model,
        "response_format": "verbose_json",
        "timestamp_granularities[]": "segment",
        "language": "en",
    }
    if glossary_prompt:
        data["prompt"] = glossary_prompt
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    with p.open("rb") as f:
        r = httpx.post(
            GROQ_ASR_URL,
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (p.name, f, mime)},
            data=data,
            timeout=120.0,
        )
    r.raise_for_status()
    payload = r.json()
    segs = payload.get("segments") or []
    out = [
        {"start": float(s["start"]), "end": float(s["end"]), "text": s["text"].strip()}
        for s in segs
        if s.get("text", "").strip()
    ]
    if not out and (payload.get("text") or "").strip():
        out = [{"start": 0.0, "end": float(payload.get("duration") or 0.0), "text": payload["text"].strip()}]
    return out


def transcribe(path, glossary_prompt=None):
    """Return raw whisper segments: [{start, end, text}].
    Uses local faster-whisper when installed; falls back to Groq Whisper if GROQ_API_KEY is set.
    Override with WHISPER_PROVIDER=local|groq|auto.
    """
    provider = os.getenv("WHISPER_PROVIDER", "auto").strip().lower() or "auto"
    if provider == "local":
        return _transcribe_local(path, glossary_prompt)
    if provider == "groq":
        return _transcribe_groq(path, glossary_prompt)
    try:
        return _transcribe_local(path, glossary_prompt)
    except _MissingLocalWhisper:
        if _groq_key():
            return _transcribe_groq(path, glossary_prompt)
        raise

def merge_segments(raw, target=SEGMENT_TARGET_SECONDS):
    """Merge short whisper segments into ~target-second chunks for retrieval."""
    out, cur = [], None
    for s in raw:
        if cur is None:
            cur = dict(s)
        else:
            cur["end"] = s["end"]
            cur["text"] += " " + s["text"]
        if cur["end"] - cur["start"] >= target:
            out.append(cur); cur = None
    if cur:
        out.append(cur)
    return out
