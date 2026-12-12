"""Speech-to-text with timestamps (faster-whisper)."""
from .config import WHISPER_MODEL, WHISPER_DEVICE, SEGMENT_TARGET_SECONDS

_model = None

def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        compute = "float16" if WHISPER_DEVICE == "cuda" else "int8"
        _model = WhisperModel(WHISPER_MODEL, device=WHISPER_DEVICE, compute_type=compute)
    return _model

def transcribe(path, glossary_prompt=None):
    """Return raw whisper segments: [{start, end, text}]. glossary_prompt = comma list of
    technical terms; passing it as initial_prompt is a cheap first glossary trick (RQ1)."""
    model = _get_model()
    segs, _info = model.transcribe(
        str(path), vad_filter=True, initial_prompt=glossary_prompt, language="en"
    )
    return [{"start": s.start, "end": s.end, "text": s.text.strip()} for s in segs]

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
