"""Anonymised faculty insights computed from data/audit.log (no usernames returned)."""
import json
from collections import Counter, defaultdict
from pathlib import Path
from . import auth


def summarize_audit(audit_path: Path = None, course: str = ""):
    """Aggregate student ask events without exposing any user or role fields."""
    path = audit_path or auth.AUDIT_FILE
    if not path.exists():
        return {
            "total_questions": 0,
            "unanswered_count": 0,
            "top_questions": [],
            "unanswered_questions": [],
            "per_day": [],
        }

    q_counts = Counter()
    q_unanswered = Counter()
    q_display = {}
    day_total = defaultdict(int)
    day_unanswered = defaultdict(int)
    total = 0
    unanswered_total = 0

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("action") != "ask":
            continue
        detail = ev.get("detail") or {}
        if course and detail.get("course") != course:
            continue
        raw_q = str(detail.get("q") or "").strip()
        if not raw_q:
            continue

        norm = " ".join(raw_q.lower().split())
        q_display.setdefault(norm, raw_q)
        found = bool(detail.get("found"))
        day = str(ev.get("time") or "")[:10] or "unknown"

        total += 1
        q_counts[norm] += 1
        day_total[day] += 1
        if not found:
            unanswered_total += 1
            q_unanswered[norm] += 1
            day_unanswered[day] += 1

    top_questions = [
        {"q": q_display[k], "count": cnt, "unanswered": q_unanswered[k]}
        for k, cnt in q_counts.most_common(10)
    ]
    unanswered_questions = [
        {"q": q_display[k], "count": cnt}
        for k, cnt in q_unanswered.most_common(10)
    ]
    per_day = [
        {"date": d, "total": day_total[d], "unanswered": day_unanswered[d]}
        for d in sorted(day_total)
    ]

    return {
        "total_questions": total,
        "unanswered_count": unanswered_total,
        "top_questions": top_questions,
        "unanswered_questions": unanswered_questions,
        "per_day": per_day,
    }
