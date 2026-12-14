"""Segment storage in one JSON file. Reads and writes share a lock, and writes are
atomic (write a temp file, then swap it in), so a reader never sees a half-written file."""
import json, os, shutil, threading, time
from .config import SEGMENTS_FILE

_lock = threading.RLock()

def load_segments():
    with _lock:
        if not SEGMENTS_FILE.exists():
            return []
        text = SEGMENTS_FILE.read_text(encoding="utf-8")
        if not text.strip():
            return []
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            shutil.copy(SEGMENTS_FILE, SEGMENTS_FILE.with_suffix(".damaged.json"))
            raise RuntimeError("segments.json is damaged. A copy was saved as segments.damaged.json")

def _write(segs):
    tmp = SEGMENTS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(segs, ensure_ascii=False, indent=1), encoding="utf-8")
    for attempt in range(5):          # Windows can briefly lock the file (antivirus, indexer)
        try:
            os.replace(tmp, SEGMENTS_FILE)
            return
        except PermissionError:
            time.sleep(0.2)
    os.replace(tmp, SEGMENTS_FILE)

def add_segments(new):
    with _lock:
        segs = load_segments()
        start = len(segs)
        for i, s in enumerate(new):
            s["id"] = start + i
        segs.extend(new)
        _write(segs)
    return new


def delete_file(file):
    with _lock:
        segs = load_segments()
        kept = [s for s in segs if s.get("file") != file]
        removed = len(segs) - len(kept)
        if removed:
            _write(kept)
        return removed
