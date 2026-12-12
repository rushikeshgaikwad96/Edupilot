"""Recall@k and MRR: vector vs BM25 vs hybrid.
testset.json: [{"q": "...", "course": "OS", "file": "<uploaded name>", "t": 754.0}]
 t = a second in the lecture where the answer is. For slides/pdf use "slide"/"page" instead of t."""
import json, sys
sys.path.insert(0, ".")
from app import store, retrieval

def is_hit(seg, item):
    if seg["file"] != item["file"]:
        return False
    if "t" in item:
        return seg.get("start", 1e9) <= item["t"] <= seg.get("end", -1)
    key = "slide" if "slide" in item else "page"
    return seg.get(key) == item[key]

def run(testset, ks=(1, 3, 5)):
    segs_all = store.load_segments()
    print(f"{'mode':8}" + "".join(f"R@{k:<5}" for k in ks) + "MRR")
    for mode in ("vector", "bm25", "hybrid"):
        hits_at = {k: 0 for k in ks}; rr = 0.0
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

if __name__ == "__main__":
    run(json.load(open(sys.argv[1] if len(sys.argv) > 1 else "eval/testset.json")))
