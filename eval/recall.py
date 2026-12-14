"""Recall@k and MRR: vector vs BM25 vs hybrid.
Usage: python eval/recall.py [--set dev|test] [--final] [path]"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from app import store, retrieval  # noqa: E402
from eval.answer_eval import resolve_eval_paths  # noqa: E402


def is_hit(seg, item):
    if seg["file"] != item["file"]:
        return False
    if "t" in item:
        return seg.get("start", 1e9) <= item["t"] <= seg.get("end", -1)
    key = "slide" if "slide" in item else "page"
    return seg.get(key) == item[key]


def run(testset, ks=(1, 3, 5)):
    if not testset:
        print("No questions in dataset.")
        return
    segs_all = store.load_segments()
    print(f"{'mode':8}" + "".join(f"R@{k:<5}" for k in ks) + "MRR")
    for mode in ("vector", "bm25", "hybrid"):
        hits_at = {k: 0 for k in ks}
        rr = 0.0
        for it in testset:
            segs = [s for s in segs_all if s["course"] == it["course"]]
            res = [s for s, _ in retrieval.search(it["q"], segs, max(ks), mode)]
            rank = next((i + 1 for i, s in enumerate(res) if is_hit(s, it)), None)
            if rank:
                rr += 1 / rank
                for k in ks:
                    hits_at[k] += rank <= k
        n = len(testset)
        print(f"{mode:8}" + "".join(f"{hits_at[k]/n:<7.2f}" for k in ks) + f"{rr/n:.2f}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?")
    ap.add_argument("--set", choices=("dev", "test"), default="dev")
    ap.add_argument("--final", action="store_true")
    args = ap.parse_args(argv)
    if args.path and "heldout" in args.path.lower() and not args.final:
        raise SystemExit("Refused: held-out path requires --set test --final.")
    ts_path, _, _ = resolve_eval_paths(args.set, args.final, "recall.py")
    target = Path(args.path) if (args.path and args.set == "dev") else ts_path
    run(json.loads(target.read_text(encoding="utf-8")))


if __name__ == "__main__":
    main()
