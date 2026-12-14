"""Tests for dev/held-out split and --final guard across eval scripts (temp files only)."""
import json
import pytest
from app import store
from eval import answer_eval, false_refusal, recall, refusal


def _setup_temp_eval(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "eval" / "heldout").mkdir(parents=True)
    dev_ts = [{"q": "What is a stochastic parrot?", "course": "lm", "file": "lec.mp4", "t": 10.0}]
    dev_rf = ["Explain the rules of chess"]
    test_ts = [{"q": "Heldout question?", "course": "lm", "file": "lec.mp4", "t": 10.0}]
    test_rf = ["Heldout out of course?"]

    (tmp_path / "eval" / "testset.json").write_text(json.dumps(dev_ts), encoding="utf-8")
    (tmp_path / "eval" / "refusal.json").write_text(json.dumps(dev_rf), encoding="utf-8")
    (tmp_path / "eval" / "heldout" / "testset_heldout.json").write_text(json.dumps(test_ts), encoding="utf-8")
    (tmp_path / "eval" / "heldout" / "refusal_heldout.json").write_text(json.dumps(test_rf), encoding="utf-8")

    store.add_segments([{
        "course": "lm", "file": "lec.mp4", "kind": "lecture",
        "start": 0.0, "end": 45.0, "text": "A language model is like a stochastic parrot.",
    }])


def test_default_is_dev_set(tmp_path, monkeypatch, capsys):
    _setup_temp_eval(tmp_path, monkeypatch)
    ts, rf, label = answer_eval.resolve_eval_paths("dev", False, "answer_eval.py")
    assert label == "PRACTICE"
    assert ts.as_posix() == "eval/testset.json"
    assert rf.as_posix() == "eval/refusal.json"

    recall.main([])
    refusal.main([])
    false_refusal.main([])
    out = capsys.readouterr().out
    assert "Held-out set:" not in out
    assert not (tmp_path / "eval" / "final_runs.log").exists()


@pytest.mark.parametrize("runner", [recall.main, refusal.main, false_refusal.main])
def test_set_test_without_final_is_refused(tmp_path, monkeypatch, runner):
    _setup_temp_eval(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        runner(["--set", "test"])
    assert not (tmp_path / "eval" / "final_runs.log").exists()


def test_answer_eval_set_test_without_final_is_refused(tmp_path, monkeypatch):
    _setup_temp_eval(tmp_path, monkeypatch)
    with pytest.raises(SystemExit):
        answer_eval.resolve_eval_paths("test", False, "answer_eval.py")
    assert not (tmp_path / "eval" / "final_runs.log").exists()


def test_set_test_with_final_runs_and_writes_log(tmp_path, monkeypatch, capsys):
    _setup_temp_eval(tmp_path, monkeypatch)
    recall.main(["--set", "test", "--final"])
    refusal.main(["--set", "test", "--final"])
    false_refusal.main(["--set", "test", "--final"])
    answer_eval.resolve_eval_paths("test", True, "answer_eval.py")

    out = capsys.readouterr().out
    assert out.count("Held-out set: run this ONCE and report the result. Do not tune any setting on it.") == 4

    log_lines = (tmp_path / "eval" / "final_runs.log").read_text(encoding="utf-8").splitlines()
    assert len(log_lines) == 4
    assert "script=recall.py" in log_lines[0]
    assert "script=refusal.py" in log_lines[1]
    assert "script=false_refusal.py" in log_lines[2]
    assert "script=answer_eval.py" in log_lines[3]
    assert "REFUSE_THRESHOLD=" in log_lines[0]
