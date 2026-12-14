"""Checks the other side of refusal: good questions must NOT be refused.
Usage: python eval/false_refusal.py [--set dev|test] [--final]"""
import argparse
import json
import sys

sys.path.insert(0, ".")
from app import store, retrieval  # noqa: E402
from app.config import REFUSE_THRESHOLD  # noqa: E402
from eval.answer_eval import resolve_eval_paths  # noqa: E402


def run(items):
    if not items:
        print("No questions in dataset.")
        return
    segs = [s for s in store.load_segments() if s["course"] == "lm"]
    ok, scores = 0, []
    for it in items:
        best = max(c for _, c in retrieval.search(it["q"], segs, 3, "vector"))
        scores.append(best)
        answered = best >= REFUSE_THRESHOLD
        ok += answered
        print(f"{'ANSWERED' if answered else 'REFUSED '}  {best:.3f}  {it['q']}")
    print(f"\nGood questions answered: {ok}/{len(items)} = {ok/len(items):.0%}  (threshold {REFUSE_THRESHOLD})")
    print(f"Lowest good score: {min(scores):.3f}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=("dev", "test"), default="dev")
    ap.add_argument("--final", action="store_true")
    args = ap.parse_args(argv)
    ts_path, _, _ = resolve_eval_paths(args.set, args.final, "false_refusal.py")
    run(json.loads(ts_path.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
