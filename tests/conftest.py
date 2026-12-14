"""Shared pytest setup: isolate DATA_DIR in a temp folder and stub embeddings."""
import os
import shutil
import tempfile
from pathlib import Path

import numpy as np
import pytest

# Set DATA_DIR BEFORE importing any app module so config.py and auth.py
# never read or write the real data/ folder.
_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="edupilot_pytest_"))
os.environ["DATA_DIR"] = str(_TEST_DATA_DIR)
os.environ["EDUPILOT_SECRET"] = "test-only-secret-key-do-not-use-in-prod"
os.environ["LLM_PROVIDER"] = "extractive"

from app import auth, config, learner, main, quiz, retrieval, store  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

assert Path(config.DATA_DIR).resolve() == _TEST_DATA_DIR.resolve()
assert Path(config.DATA_DIR).resolve() != Path("data").resolve()


def pytest_sessionfinish(session, exitstatus):
    """Clean up the temporary test data directory after all tests finish."""
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch):
    """Reset temp DB rows, segments, uploads, login failures, and stub embeddings for each test."""
    with auth._db() as c:
        c.execute("DELETE FROM users")
    c.close()
    qc = quiz._db()
    try:
        with qc:
            qc.execute("DELETE FROM quiz_items")
            qc.execute("DELETE FROM quiz_answers")
    finally:
        qc.close()
    lc = learner._db()
    try:
        with lc:
            lc.execute("DELETE FROM concept_mastery")
    finally:
        lc.close()

    for path in (config.SEGMENTS_FILE, auth.AUDIT_FILE):
        if path.exists():
            path.unlink()
    if config.UPLOAD_DIR.exists():
        shutil.rmtree(config.UPLOAD_DIR)
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    auth._failures.clear()
    main.jobs.clear()
    retrieval._cache.update(n=-1, segs=None, bm25=None, emb=None)
    monkeypatch.setenv("LLM_PROVIDER", "extractive")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("ANSWER_LANGUAGE", raising=False)

    def fake_embed(texts):
        # Fast, deterministic unit vectors so tests never download BGE-small.
        vecs = []
        for t in texts:
            v = np.array([1.0, float("parrot" in t.lower()) * 5.0, 0.5], dtype=float)
            vecs.append(v / np.linalg.norm(v))
        return np.asarray(vecs)

    monkeypatch.setattr(retrieval, "embed", fake_embed)
    yield


@pytest.fixture()
def client():
    return TestClient(main.app)


@pytest.fixture()
def seeded_env():
    """Create a faculty user, an enrolled student, an unenrolled student, and one lecture."""
    auth.create_user("prof1", "FacultyPass1", "faculty")
    auth.create_user("alice", "StudentPass1", "student", courses="lm")
    auth.create_user("bob", "StudentPass1", "student", courses="")

    media_name = "demo_lecture.mp4"
    (config.UPLOAD_DIR / media_name).write_bytes(b"0123456789abcdef")
    store.add_segments([
        {
            "course": "lm",
            "file": media_name,
            "kind": "lecture",
            "start": 0.0,
            "end": 45.0,
            "text": "A language model is like a stochastic parrot predicting the next word.",
        }
    ])

    return {
        "course": "lm",
        "file": media_name,
        "faculty_token": auth.make_token(auth.get_user("prof1")),
        "alice_token": auth.make_token(auth.get_user("alice")),
        "bob_token": auth.make_token(auth.get_user("bob")),
    }
