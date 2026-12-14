"""Refusal accuracy: out-of-lecture questions should score below REFUSE_THRESHOLD.
Usage: python eval/refusal.py [--set dev|test] [--final]"""
import argparse
import json
import sys

sys.path.insert(0, ".")
from app import store, retrieval  # noqa: E402
from app.config import REFUSE_THRESHOLD  # noqa: E402
from eval.answer_eval import resolve_eval_paths  # noqa: E402


def run(qs):
    if not qs:
        print("No questions in dataset.")
        return
    segs = [s for s in store.load_segments() if s["course"] == "lm"]
    ok = 0
    for q in qs:
        best = max(c for _, c in retrieval.search(q, segs, 3, "vector"))
        refused = best < REFUSE_THRESHOLD
        ok += refused
        print(f"{'REFUSED ' if refused else 'ANSWERED'}  {best:.3f}  {q}")
    print(f"\nRefusal accuracy: {ok}/{len(qs)} = {ok/len(qs):.0%}  (threshold {REFUSE_THRESHOLD})")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=("dev", "test"), default="dev")
    ap.add_argument("--final", action="store_true")
    args = ap.parse_args(argv)
    _, rf_path, _ = resolve_eval_paths(args.set, args.final, "refusal.py")
    run(json.loads(rf_path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
