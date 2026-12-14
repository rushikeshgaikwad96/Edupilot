"""Learner model: per-concept mastery and SM-2 spaced repetition in SQLite."""
import sqlite3
from datetime import datetime, timedelta, timezone
from . import auth


def _db():
    c = sqlite3.connect(auth.DB)
    c.row_factory = sqlite3.Row
    c.execute(
        "CREATE TABLE IF NOT EXISTS concept_mastery ("
        "user TEXT NOT NULL, course TEXT NOT NULL, concept TEXT NOT NULL, "
        "mastery REAL NOT NULL DEFAULT 0.0, attempts INTEGER NOT NULL DEFAULT 0, "
        "correct_count INTEGER NOT NULL DEFAULT 0, repetitions INTEGER NOT NULL DEFAULT 0, "
        "interval_days INTEGER NOT NULL DEFAULT 0, ease REAL NOT NULL DEFAULT 2.5, "
        "due_at TEXT NOT NULL, last_reviewed TEXT NOT NULL, "
        "prompt TEXT NOT NULL DEFAULT '', answer TEXT NOT NULL DEFAULT '', "
        "file TEXT NOT NULL DEFAULT '', start REAL, end REAL, "
        "PRIMARY KEY (user, course, concept))"
    )
    return c


def _today_utc():
    return datetime.now(timezone.utc).date()


def sm2_update(reps, interval, ease, quality):
    """Standard SM-2 step. quality in 0..5 (<3 resets repetition streak)."""
    if quality < 3:
        new_reps = 0
        new_interval = 0  # keep due today so weak concepts stay in today's queue
    else:
        if reps == 0:
            new_interval = 1
        elif reps == 1:
            new_interval = 6
        else:
            new_interval = max(1, round(interval * ease))
        new_reps = reps + 1
    new_ease = max(1.3, ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)))
    return new_reps, new_interval, round(new_ease, 3)


def record_review(
    username,
    course,
    concept,
    quality,
    prompt="",
    answer="",
    file="",
    start=None,
    end=None,
    today=None,
):
    if not (0 <= quality <= 5):
        raise ValueError("quality must be between 0 and 5.")
    clean_concept = " ".join(concept.strip().split())
    if not clean_concept:
        raise ValueError("concept cannot be empty.")

    day = today or _today_utc()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    c = _db()
    try:
        row = c.execute(
            "SELECT * FROM concept_mastery WHERE user=? AND course=? AND concept=?",
            (username, course, clean_concept),
        ).fetchone()

        reps = row["repetitions"] if row else 0
        interval = row["interval_days"] if row else 0
        ease = row["ease"] if row else 2.5
        attempts = (row["attempts"] if row else 0) + 1
        correct_n = (row["correct_count"] if row else 0) + (1 if quality >= 3 else 0)

        new_reps, new_interval, new_ease = sm2_update(reps, interval, ease, quality)
        due_date = (day + timedelta(days=new_interval)).isoformat()
        accuracy = correct_n / attempts
        mastery = round(0.6 * accuracy + 0.4 * min(1.0, new_reps / 3.0), 3)

        keep_prompt = prompt or (row["prompt"] if row else "")
        keep_answer = answer or (row["answer"] if row else "")
        keep_file = file or (row["file"] if row else "")
        keep_start = start if start is not None else (row["start"] if row else None)
        keep_end = end if end is not None else (row["end"] if row else None)

        with c:
            c.execute(
                "INSERT INTO concept_mastery "
                "(user, course, concept, mastery, attempts, correct_count, repetitions, "
                "interval_days, ease, due_at, last_reviewed, prompt, answer, file, start, end) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(user, course, concept) DO UPDATE SET "
                "mastery=excluded.mastery, attempts=excluded.attempts, "
                "correct_count=excluded.correct_count, repetitions=excluded.repetitions, "
                "interval_days=excluded.interval_days, ease=excluded.ease, "
                "due_at=excluded.due_at, last_reviewed=excluded.last_reviewed, "
                "prompt=excluded.prompt, answer=excluded.answer, "
                "file=excluded.file, start=excluded.start, end=excluded.end",
                (
                    username, course, clean_concept, mastery, attempts, correct_n,
                    new_reps, new_interval, new_ease, due_date, now_iso,
                    keep_prompt, keep_answer, keep_file, keep_start, keep_end,
                ),
            )
    finally:
        c.close()

    return {
        "course": course,
        "concept": clean_concept,
        "mastery": mastery,
        "attempts": attempts,
        "correct_count": correct_n,
        "repetitions": new_reps,
        "interval_days": new_interval,
        "ease": new_ease,
        "due_at": due_date,
    }


def get_revision(username, course="", allowed_courses=None, today=None):
    day_iso = (today or _today_utc()).isoformat()
    c = _db()
    try:
        if course:
            rows = c.execute(
                "SELECT * FROM concept_mastery WHERE user=? AND course=? ORDER BY mastery ASC, concept ASC",
                (username, course),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM concept_mastery WHERE user=? ORDER BY mastery ASC, concept ASC",
                (username,),
            ).fetchall()
    finally:
        c.close()

    items = []
    for r in rows:
        if allowed_courses is not None and r["course"] not in allowed_courses:
            continue
        items.append({
            "course": r["course"],
            "concept": r["concept"],
            "mastery": r["mastery"],
            "attempts": r["attempts"],
            "correct_count": r["correct_count"],
            "repetitions": r["repetitions"],
            "interval_days": r["interval_days"],
            "due_at": r["due_at"],
            "prompt": r["prompt"],
            "answer": r["answer"],
            "file": r["file"],
            "start": r["start"],
            "end": r["end"],
        })

    due_items = [it for it in items if it["due_at"] <= day_iso]
    return {"due_count": len(due_items), "due_items": due_items, "mastery": items}
