"""Tests for sentence-level answer verification (app/verify.py and /ask).
No network and no real key: httpx.post is replaced by a fake."""
import json
import pytest
from app import auth, llm, main, retrieval, store, verify


SOURCES = [
    {"text": "A language model is like a stochastic parrot predicting the next word."}
]


class FakeResp:
    def __init__(self, status=200, content='{"supported": [true]}'):
        self.status_code = status
        self._content = content
        self.text = "error body"

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


def test_verify_keeps_all_supported_sentences(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    seen = []

    def fake_post(url, **kwargs):
        seen.append((url, kwargs))
        return FakeResp(content='{"supported": [true, true]}')

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    res = verify.verify("First sentence [1]. Second sentence [1].", SOURCES)
    assert res == {"answer": "First sentence [1]. Second sentence [1].", "verified": True, "removed": 0}
    assert len(seen) == 1
    assert seen[0][0].endswith("/chat/completions")
    assert seen[0][1]["headers"]["Authorization"] == "Bearer gsk_test_only"


def test_verify_removes_unsupported_sentences_and_strips_fences(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *a, **k: FakeResp(content='```json\n{"supported": [true, false, true]}\n```'),
    )
    ans = "A language model predicts words [1]. It also bakes bread [1]. It acts like a stochastic parrot [1]."
    res = verify.verify(ans, SOURCES)
    assert res == {
        "answer": "A language model predicts words [1]. It acts like a stochastic parrot [1].",
        "verified": True,
        "removed": 1,
    }


def test_verify_all_unsupported_returns_empty(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResp(content='{"supported": [false, false]}'))
    res = verify.verify("Claim one [1]. Claim two [1].", SOURCES)
    assert res == {"answer": "", "verified": True, "removed": 2}


@pytest.mark.parametrize("bad_reply", [
    FakeResp(status=500),
    FakeResp(content="not json at all"),
    FakeResp(content='{"supported": [true]}'),       # wrong length (expects 2)
    FakeResp(content='{"supported": ["yes", "no"]}'), # non-booleans
])
def test_verify_fails_safe_without_leaking_key(monkeypatch, capsys, bad_reply):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_do_not_leak")
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: bad_reply)

    ans = "First sentence [1]. Second sentence [1]."
    res = verify.verify(ans, SOURCES)
    assert res == {"answer": ans, "verified": False, "removed": 0}
    assert "gsk_secret_do_not_leak" not in capsys.readouterr().out


def test_verify_fails_safe_on_network_error(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")

    def down(*a, **k):
        raise llm.httpx.ConnectError("no internet")

    monkeypatch.setattr(llm.httpx, "post", down)
    ans = "First sentence [1]."
    assert verify.verify(ans, SOURCES) == {"answer": ans, "verified": False, "removed": 0}


def test_ask_verifies_and_removes_unsupported_sentence(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    replies = iter([
        FakeResp(content="A stochastic parrot mimics words [1]. Parrots live 500 years [1]."),
        FakeResp(content='{"supported": [true, false]}'),
    ])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(replies))

    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert body["verified"] is True
    assert body["removed"] == 1
    assert body["mode"] == "llm"
    assert body["answer"] == "A stochastic parrot mimics words [1]."


def test_ask_returns_not_found_when_all_sentences_removed(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    replies = iter([
        FakeResp(content="Unsupported claim one [1]. Unsupported claim two [1]."),
        FakeResp(content='{"supported": [false, false]}'),
    ])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(replies))

    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is False
    assert body["verified"] is True
    assert body["removed"] == 2
    assert body["citations"] == []
    assert body["answer"].startswith("Not found in course material")


def test_ask_fails_safe_with_unverified_mode(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    calls = {"n": 0}

    def fake_post(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResp(content="A stochastic parrot predicts the next word [1].")
        raise llm.httpx.ConnectError("verifier unreachable")

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert body["verified"] is False
    assert body["removed"] == 0
    assert body["mode"] == "unverified"
    assert body["answer"] == "A stochastic parrot predicts the next word [1]."


def test_ask_extractive_skips_verifier(client, seeded_env, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network must not be called in extractive mode")

    monkeypatch.setattr(llm.httpx, "post", boom)
    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert body["mode"] == "extractive"
    assert body["verified"] is False
    assert body["removed"] == 0


def test_verify_not_affected_by_answer_language(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    monkeypatch.setenv("ANSWER_LANGUAGE", "English")
    seen = {}

    def fake_post(url, **kwargs):
        seen.update(kwargs)
        return FakeResp(content='{"supported": [true]}')

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    res = verify.verify("A language model predicts the next word [1].", SOURCES)
    assert res == {"answer": "A language model predicts the next word [1].", "verified": True, "removed": 0}
    msgs = seen["json"]["messages"]
    assert msgs[0]["content"] == verify.VERIFY_SYSTEM
    assert "Always answer in English" not in msgs[0]["content"]
    assert "Answer language:" not in msgs[1]["content"]


def test_verify_prompt_requires_direct_support(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    seen = {}
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: (seen.update(k), FakeResp())[1])
    verify.verify("A language model predicts the next word [1].", SOURCES)
    sys_msg = seen["json"]["messages"][0]["content"]
    assert "states it directly" in sys_msg
    assert "inferences" in sys_msg
    assert "advice" in sys_msg
    assert "general knowledge" in sys_msg
    assert "NOT supported" in sys_msg


def test_ask_partial_coverage_sentence_passes_through(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    replies = iter([
        FakeResp(content="The lecture only partly covers this. A stochastic parrot predicts the next word [1]."),
        FakeResp(content='{"supported": [true, true]}'),
    ])
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: next(replies))

    r = client.post(
        "/ask",
        json={"q": "How do we train a parrot model?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is True
    assert body["verified"] is True
    assert body["removed"] == 0
    assert body["answer"].startswith("The lecture only partly covers this.")


def test_ask_citations_include_segment_text(client, seeded_env):
    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    cites = r.json()["citations"]
    assert len(cites) == 1
    assert cites[0]["text"] == "A language model is like a stochastic parrot predicting the next word."


def test_ask_verifier_never_receives_beyond_part(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    seen = []
    replies = iter([
        FakeResp(content="===LECTURE===\nA stochastic parrot mimics words [1].\n===BEYOND===\nBEYOND_GENERAL_ONLY"),
        FakeResp(content='{"supported": [true]}'),
    ])

    def fake_post(url, **kwargs):
        seen.append(kwargs)
        return next(replies)

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert len(seen) == 2
    assert "BEYOND_GENERAL_ONLY" not in seen[1]["json"]["messages"][1]["content"]
    assert body["answer"] == "A stochastic parrot mimics words [1]."
    assert body["extra"] == "BEYOND_GENERAL_ONLY"
    assert body["extra_label"] == main.EXTRA_LABEL
    assert body["verified"] is True


def test_ask_lecture_not_found_with_extra_returns_found_true(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    monkeypatch.setattr(
        retrieval,
        "search",
        lambda q, segs, k, mode: [({"course": "lm", "file": seeded_env["file"], "kind": "lecture", "text": "A language model is like a stochastic parrot."}, 0.8)],
    )
    calls = {"n": 0}

    def fake_post(url, **kwargs):
        calls["n"] += 1
        return FakeResp(content="===LECTURE===\nNOT_FOUND\n===BEYOND===\nAn API is an interface between two programs.")

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    r = client.post(
        "/ask",
        json={"q": "How do I call a REST API?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert calls["n"] == 1
    assert body["found"] is True
    assert body["answer"] == "The lecture does not cover this."
    assert body["extra"] == "An API is an interface between two programs."
    assert body["extra_label"] == main.EXTRA_LABEL


def test_ask_threshold_failing_returns_can_try_general_and_no_model_call(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    monkeypatch.setattr(
        retrieval,
        "search",
        lambda q, segs, k, mode: [({"course": "lm", "file": seeded_env["file"], "kind": "lecture", "text": "irrelevant"}, 0.1)],
    )

    def boom(*a, **k):
        raise AssertionError("model must not be called when below threshold")

    monkeypatch.setattr(llm.httpx, "post", boom)
    r = client.post(
        "/ask",
        json={"q": "Explain the rules of chess", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["found"] is False
    assert body["can_try_general"] is True
    assert body["extra"] is None
    assert body["answer"].startswith("Not found in course material")


def test_ask_general_blocks_unenrolled_and_missing_token(client, seeded_env):
    assert client.post("/ask_general", json={"q": "What is chess?", "course": "lm"}).status_code == 401
    r_unenrolled = client.post(
        "/ask_general",
        json={"q": "What is chess?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['bob_token']}"},
    )
    assert r_unenrolled.status_code == 403


def test_ask_general_sends_only_question_and_logs_audit(client, seeded_env, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")
    seen = {}

    def fake_post(url, **kwargs):
        seen.update(kwargs)
        return FakeResp(content="Chess is a two-player strategy board game.")

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    r = client.post(
        "/ask_general",
        json={"q": "Explain the rules of chess", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["extra"] == "Chess is a two-player strategy board game."
    assert body["extra_label"] == main.EXTRA_LABEL

    user_msg = seen["json"]["messages"][1]["content"]
    assert "stochastic parrot" not in user_msg
    assert "Explain the rules of chess" in user_msg

    entries = [json.loads(line) for line in auth.AUDIT_FILE.read_text(encoding="utf-8").splitlines()]
    assert any(e["action"] == "ask_general" and e["user"] == "alice" for e in entries)


def test_ask_general_without_model_returns_clear_message(client, seeded_env):
    r = client.post(
        "/ask_general",
        json={"q": "Explain the rules of chess", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["extra"] is None
    assert "No AI model is configured" in body["message"]


def test_ask_citations_include_file_and_segment_times_for_every_source(client, seeded_env, monkeypatch):
    second_file = "second_lecture.mp4"
    store.add_segments([
        {
            "course": "lm",
            "file": second_file,
            "kind": "lecture",
            "start": 45.0,
            "end": 90.0,
            "text": "Another lecture explains stochastic parrot behavior in detail.",
        }
    ])
    retrieval._cache.update(n=-1, segs=None, bm25=None, emb=None)
    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": "lm"},
        headers={"Authorization": f"Bearer {seeded_env['alice_token']}"},
    )
    assert r.status_code == 200
    cites = r.json()["citations"]
    assert len(cites) == 2
    assert {c["file"] for c in cites} == {seeded_env["file"], second_file}
    for c in cites:
        assert isinstance(c["file"], str) and c["file"]
        assert isinstance(c["start"], (int, float))
        assert isinstance(c["end"], (int, float)) and c["end"] > c["start"]
