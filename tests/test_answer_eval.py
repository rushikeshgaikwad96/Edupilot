"""Tests for eval/answer_eval.py using fake httpx, temp cache, and no network."""
import csv
from app import llm, verify
from eval import answer_eval


SEGS = [
    {
        "course": "lm",
        "file": "demo_lecture.mp4",
        "kind": "lecture",
        "start": 0.0,
        "end": 45.0,
        "text": "A language model is like a stochastic parrot predicting the next word.",
    }
]


class FakeUsageResp:
    def __init__(self, content="", total_tokens=42, status=200, headers=None):
        self.status_code = status
        self._content = content
        self._tokens = total_tokens
        self.text = "rate limited" if status == 429 else "ok"
        self.headers = headers or {}

    def json(self):
        return {
            "choices": [{"message": {"content": self._content}}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 12, "total_tokens": self._tokens},
        }


def test_judge_prompt_is_separate_from_verifier():
    assert answer_eval.JUDGE_SYSTEM != verify.VERIFY_SYSTEM
    assert "verdicts" in answer_eval.JUDGE_SYSTEM


def test_evaluate_compares_modes_caches_and_excludes_failed_rows(monkeypatch, tmp_path):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_never_log")
    monkeypatch.setenv("GROQ_MODEL", "writer-model")
    monkeypatch.setenv("GROQ_JUDGE_MODEL", "judge-model")
    monkeypatch.setattr(answer_eval.time, "sleep", lambda *_: None)
    answer_eval._TPM_LOG.clear()

    judge_inputs, models_seen = [], []

    def fake_post(url, **kwargs):
        msgs = kwargs["json"]["messages"]
        models_seen.append(kwargs["json"]["model"])
        sys_msg = msgs[0]["content"]
        if sys_msg == answer_eval.JUDGE_SYSTEM:
            judge_inputs.append(msgs[1]["content"])
            return FakeUsageResp('{"verdicts": [{"claim": 1, "grounded": true}]}', total_tokens=999)
        if sys_msg == verify.VERIFY_SYSTEM:
            return FakeUsageResp('{"supported": [true, false]}', total_tokens=20)
        return FakeUsageResp(
            "===LECTURE===\nA stochastic parrot mimics words [1]. Extra uncited sentence.\n"
            "===BEYOND===\nBEYOND_GENERAL_INFO",
            total_tokens=50,
        )

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    cache_dir = tmp_path / "cache"
    out_md = tmp_path / "results.md"
    out_csv = tmp_path / "results.csv"

    md, summaries, _, stats = answer_eval.evaluate(
        SEGS, [{"q": "What is a stochastic parrot?"}], ["Explain the rules of chess"],
        out_md=out_md, out_csv=out_csv, cache_dir=cache_dir, throttle_sleep=0.0,
    )
    assert "judge-model" in models_seen and "writer-model" in models_seen
    assert all("BEYOND_GENERAL_INFO" not in txt for txt in judge_inputs)
    assert stats["cache_hits"] >= 1
    assert "gsk_secret_never_log" not in md

    # Second run with same cache_dir makes 0 new HTTP calls
    monkeypatch.setattr(llm.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should use cache")))
    _, _, _, stats2 = answer_eval.evaluate(
        SEGS, [{"q": "What is a stochastic parrot?"}], ["Explain the rules of chess"],
        out_md=out_md, out_csv=out_csv, cache_dir=cache_dir, throttle_sleep=0.0,
    )
    assert stats2["calls_made"] == 0 and stats2["cache_hits"] >= 3

    with out_csv.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert any(r["mode"] == "groq_unverified" and r["uncited_sentences"] == "1" for r in rows)
    assert any(r["mode"] == "groq_verified" and r["has_extra"] == "True" and r["beyond_text"] == "BEYOND_GENERAL_INFO" for r in rows)


def test_rate_limit_retries_and_failed_row_excluded(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_never_log")
    monkeypatch.delenv("GROQ_JUDGE_MODEL", raising=False)
    sleeps = []
    monkeypatch.setattr(answer_eval.time, "sleep", lambda s: sleeps.append(s))
    answer_eval._TPM_LOG.clear()

    # Always 429 on writer -> retries 4 times (5 attempts) then marks row failed
    monkeypatch.setattr(
        llm.httpx,
        "post",
        lambda *a, **k: FakeUsageResp(status=429, headers={"Retry-After": "12"}),
    )
    out_md = tmp_path / "results.md"
    out_csv = tmp_path / "results.csv"
    md, summaries, _, stats = answer_eval.evaluate(
        SEGS, [{"q": "What is a stochastic parrot?"}], [],
        out_md=out_md, out_csv=out_csv, cache_dir=tmp_path / "cache", throttle_sleep=0.0,
    )
    out = capsys.readouterr().out
    assert "WARNING: GROQ_JUDGE_MODEL is not set" in out
    assert stats["rate_limits"] == 15  # 5 attempts x (extractive judge + 2 AI modes)
    assert 12.0 in sleeps
    by_mode = {s["mode"]: s for s in summaries}
    assert by_mode["groq_unverified"]["failed_count"] == 1
    assert by_mode["groq_unverified"]["faithfulness"] == "N/A"
    assert "gsk_secret_never_log" not in md and "gsk_secret_never_log" not in out


def test_evaluate_without_key_runs_extractive_only(monkeypatch, tmp_path):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    md, summaries, _, _ = answer_eval.evaluate(
        SEGS, [{"q": "What is a stochastic parrot?"}], ["Explain the rules of chess"],
        out_md=tmp_path / "r.md", out_csv=tmp_path / "r.csv", cache_dir=tmp_path / "c", throttle_sleep=0.0,
    )
    assert summaries[0]["mode"] == "extractive" and summaries[0]["skipped"] is False
    assert summaries[1]["skipped"] is True and summaries[2]["skipped"] is True
    assert "skipped (no `GROQ_API_KEY`)" in md
