"""Tests for A7 anonymised faculty insights endpoint."""
import json
from app import auth


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_insights_requires_faculty_role(client, seeded_env):
    assert client.get("/faculty/insights").status_code == 401
    assert client.get("/faculty/insights", headers=_h(seeded_env["alice_token"])).status_code == 403
    assert client.get("/faculty/insights", headers=_h(seeded_env["bob_token"])).status_code == 403


def test_insights_aggregates_without_exposing_usernames(client, seeded_env):
    entries = [
        {"time": "2026-12-12T10:00:00+00:00", "user": "alice", "role": "student", "action": "ask",
         "detail": {"course": "lm", "q": "What is RLHF?", "found": False}},
        {"time": "2026-12-12T11:00:00+00:00", "user": "bob", "role": "student", "action": "ask",
         "detail": {"course": "lm", "q": "  what is rlhf? ", "found": False}},
        {"time": "2026-12-13T09:00:00+00:00", "user": "alice", "role": "student", "action": "ask",
         "detail": {"course": "lm", "q": "What is a stochastic parrot?", "found": True}},
        {"time": "2026-12-13T09:05:00+00:00", "user": "alice", "role": "student", "action": "ask",
         "detail": {"course": "os", "q": "What is deadlock?", "found": True}},
        {"time": "2026-12-13T09:10:00+00:00", "user": "alice", "role": "student", "action": "login", "detail": {}},
    ]
    auth.AUDIT_FILE.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")

    r = client.get("/faculty/insights", headers=_h(seeded_env["faculty_token"]))
    assert r.status_code == 200
    body = r.json()
    raw = json.dumps(body)
    assert "alice" not in raw and "bob" not in raw
    assert body["total_questions"] == 4
    assert body["unanswered_count"] == 2
    assert body["top_questions"][0]["count"] == 2
    assert body["top_questions"][0]["unanswered"] == 2
    assert body["unanswered_questions"][0]["count"] == 2
    assert body["per_day"] == [
        {"date": "2026-12-12", "total": 2, "unanswered": 2},
        {"date": "2026-12-13", "total": 2, "unanswered": 0},
    ]

    # Optional course filter
    r_lm = client.get("/faculty/insights?course=lm", headers=_h(seeded_env["faculty_token"]))
    assert r_lm.status_code == 200
    assert r_lm.json()["total_questions"] == 3
