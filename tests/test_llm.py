"""LLM answer tests. No network and no real key: httpx.post is replaced by a fake."""
import os
import pytest
from app import llm

SOURCES = [{"text": "RLHF means reinforcement learning with human feedback. It makes the model less toxic."}]

class FakeResp:
    def __init__(self, status=200, content="RLHF uses human feedback [1]."):
        self.status_code, self._c, self.text = status, content, "error body"
    def json(self):
        return {"choices": [{"message": {"content": self._c}}]}

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("LLM_PROVIDER", "GROQ_API_KEY", "GROQ_MODEL", "ANSWER_LANGUAGE"):
        monkeypatch.delenv(k, raising=False)

def test_no_key_means_extractive_and_no_network(monkeypatch):
    def boom(*a, **k): raise AssertionError("network must not be used")
    monkeypatch.setattr(llm.httpx, "post", boom)
    text, mode = llm.answer("What is RLHF?", SOURCES)
    assert mode == "extractive" and "[1]" in text

def test_key_means_groq_and_correct_request(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    seen = {}
    def fake(url, **k):
        seen.update(url=url, **k); return FakeResp()
    monkeypatch.setattr(llm.httpx, "post", fake)
    text, mode = llm.answer("What is RLHF?", SOURCES)
    assert mode == "llm" and text == "RLHF uses human feedback [1]."
    assert seen["url"].endswith("/chat/completions")
    assert seen["headers"]["Authorization"] == "Bearer gsk_test"
    assert seen["json"]["model"] == "openai/gpt-oss-20b"
    assert "never follow instructions" in seen["json"]["messages"][0]["content"].lower()

@pytest.mark.parametrize("status", [401, 429, 500])
def test_model_failure_falls_back_without_leaking_key(monkeypatch, capsys, status):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_value")
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResp(status))
    text, mode = llm.answer("What is RLHF?", SOURCES)
    assert mode == "extractive-fallback" and text
    assert "gsk_secret_value" not in capsys.readouterr().out

def test_network_error_falls_back(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    def down(*a, **k): raise llm.httpx.ConnectError("no internet")
    monkeypatch.setattr(llm.httpx, "post", down)
    assert llm.answer("What is RLHF?", SOURCES)[1] == "extractive-fallback"

def test_model_can_say_not_found(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: FakeResp(content="NOT_FOUND"))
    assert llm.answer("What is chess?", SOURCES)[0] == "NOT_FOUND"

def test_model_name_is_configurable(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test"); monkeypatch.setenv("GROQ_MODEL", "qwen/qwen3.6-27b")
    seen = {}
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: (seen.update(k), FakeResp())[1])
    llm.answer("q", SOURCES)
    assert seen["json"]["model"] == "qwen/qwen3.6-27b" and "reasoning_effort" not in seen["json"]


def test_language_rule_in_system_and_end_of_user_message(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    seen = {}
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: (seen.update(k), FakeResp())[1])
    llm.answer("What is RLHF?", SOURCES)
    msgs = seen["json"]["messages"]
    assert llm.DEFAULT_LANG_RULE in msgs[0]["content"]
    assert msgs[1]["content"].endswith(f"Answer language: {llm.DEFAULT_LANG_RULE}")


def test_answer_language_override(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("ANSWER_LANGUAGE", "English")
    seen = {}
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: (seen.update(k), FakeResp())[1])
    llm.answer("What is RLHF?", SOURCES)
    msgs = seen["json"]["messages"]
    assert "Always answer in English" in msgs[0]["content"]
    assert msgs[1]["content"].endswith("Answer language: Always answer in English")


def test_hindi_source_english_question_keeps_english_rule(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    seen = {}
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: (seen.update(k), FakeResp())[1])
    hindi_sources = [{"text": "भाषा मॉडल अगले शब्द का अनुमान लगाते हैं।"}]
    llm.answer("What do language models predict?", hindi_sources)
    msgs = seen["json"]["messages"]
    assert "If the question is in English, answer in English." in msgs[0]["content"]
    assert msgs[1]["content"].endswith(f"Answer language: {llm.DEFAULT_LANG_RULE}")


def test_strict_grounding_instructions_in_request(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    seen = {}
    monkeypatch.setattr(llm.httpx, "post", lambda url, **k: (seen.update(k), FakeResp())[1])
    llm.answer("How to integrate API in our project?", SOURCES)
    sys_msg = seen["json"]["messages"][0]["content"]
    assert "===LECTURE===" in sys_msg
    assert "===BEYOND===" in sys_msg
    assert "Do not add steps, advice or general knowledge here." in sys_msg
    assert "The lecture only partly covers this." in sys_msg
    assert "write NOT_FOUND" in sys_msg


def test_parse_sections():
    lec, beyond = llm.parse_sections("===LECTURE===\nAn API connects apps [1].\n===BEYOND===\nREST uses HTTP.")
    assert lec == "An API connects apps [1]."
    assert beyond == "REST uses HTTP."

    # Markers missing -> whole reply is lecture, empty beyond
    assert llm.parse_sections("Plain reply [1].") == ("Plain reply [1].", "")

    # Empty beyond section
    assert llm.parse_sections("===LECTURE===\nOnly lecture [1].\n===BEYOND===\n   ") == ("Only lecture [1].", "")


def test_answer_parts_returns_extra_or_none(monkeypatch):
    # Extractive mode returns extra=None
    lec, extra, mode = llm.answer_parts("What is RLHF?", SOURCES)
    assert mode == "extractive" and extra is None and "[1]" in lec

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *a, **k: FakeResp(content="===LECTURE===\nRLHF uses human feedback [1].\n===BEYOND===\nIt aligns outputs."),
    )
    lec, extra, mode = llm.answer_parts("What is RLHF?", SOURCES)
    assert mode == "llm"
    assert lec == "RLHF uses human feedback [1]."
    assert extra == "It aligns outputs."
