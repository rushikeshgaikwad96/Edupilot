"""Tests for A6 SM-2 learner model, mastery scores, and revision endpoints."""
import json
from datetime import date, timedelta
from app import learner, llm, quiz


class FakeResp:
    def __init__(self, content):
        self.status_code = 200
        self._c = content
        self.text = "ok"

    def json(self):
        return {"choices": [{"message": {"content": self._c}}]}


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_sm2_schedule_progression_and_reset():
    r1 = learner.record_review("alice", "lm", "RLHF", 4, today=date(2026, 12, 1))
    assert r1["repetitions"] == 1 and r1["interval_days"] == 1 and r1["due_at"] == "2026-12-02"

    r2 = learner.record_review("alice", "lm", "RLHF", 4, today=date(2026, 12, 2))
    assert r2["repetitions"] == 2 and r2["interval_days"] == 6 and r2["due_at"] == "2026-12-08"

    # Quality < 3 resets streak and keeps concept due today
    r3 = learner.record_review("alice", "lm", "RLHF", 1, today=date(2026, 12, 8))
    assert r3["repetitions"] == 0 and r3["interval_days"] == 0 and r3["due_at"] == "2026-12-08"


def test_revision_permissions_and_unknown_file(client, seeded_env):
    assert client.get("/revision?course=lm").status_code == 401
    assert client.post("/revision/review", json={"course": "lm", "concept": "RLHF", "quality": 4}).status_code == 401

    bh = _h(seeded_env["bob_token"])
    assert client.get("/revision?course=lm", headers=bh).status_code == 403
    assert client.post("/revision/review", json={"course": "lm", "concept": "RLHF", "quality": 4}, headers=bh).status_code == 403

    ah = _h(seeded_env["alice_token"])
    assert client.post(
        "/revision/review",
        json={"course": "lm", "concept": "RLHF", "quality": 4, "file": "missing.mp4"},
        headers=ah,
    ).status_code == 404


def test_quiz_answer_and_flashcard_review_update_mastery_and_due(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    mcq = json.dumps({
        "question": "What does Buddy use?",
        "options": ["Rules", "Probability", "Vision", "GPS"],
        "correct_index": 1,
        "explanation": "Uses probability.",
    })
    replies = iter([FakeResp(mcq), FakeResp('{"choice": 1}')])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(replies))

    fh = _h(seeded_env["faculty_token"])
    rg = client.post("/quiz/generate", json={"course": "lm", "file": seeded_env["file"], "n": 1}, headers=fh).json()
    item_id = rg["items"][0]["id"]
    client.post(f"/quiz/{item_id}/approve", headers=fh)

    ah = _h(seeded_env["alice_token"])
    # Wrong quiz answer -> due today (interval 0), mastery < 0.5
    client.post(f"/quiz/{item_id}/answer", json={"choice": 0}, headers=ah)
    # Flashcard marked "Got it" -> scheduled +1 day (not due today)
    r_rev = client.post(
        "/revision/review",
        json={"course": "lm", "concept": "Stochastic", "quality": 4, "prompt": "____ parrot", "answer": "Stochastic"},
        headers=ah,
    )
    assert r_rev.status_code == 200
    assert r_rev.json()["due_at"] == (learner._today_utc() + timedelta(days=1)).isoformat()

    rev = client.get("/revision?course=lm", headers=ah).json()
    assert rev["due_count"] == 1
    assert len(rev["mastery"]) == 2
    assert rev["due_items"][0]["concept"] == "What does Buddy use?"
