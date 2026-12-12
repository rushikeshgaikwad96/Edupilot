"""Refusal accuracy: out-of-lecture questions should score below REFUSE_THRESHOLD.
Usage: python eval/refusal.py"""
import json, sys
sys.path.insert(0, ".")
from app import store, retrieval
from app.config import REFUSE_THRESHOLD

segs = [s for s in store.load_segments() if s["course"] == "lm"]
qs = json.load(open("eval/refusal.json"))
ok = 0
for q in qs:
    best = max(c for _, c in retrieval.search(q, segs, 3, "vector"))
    refused = best < REFUSE_THRESHOLD
    ok += refused
    print(f"{'REFUSED ' if refused else 'ANSWERED'}  {best:.3f}  {q}")
print(f"\nRefusal accuracy: {ok}/{len(qs)} = {ok/len(qs):.0%}  (threshold {REFUSE_THRESHOLD})")
