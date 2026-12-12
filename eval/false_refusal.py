"""Checks the other side of refusal: good questions must NOT be refused.
Usage: python eval/false_refusal.py"""
import json, sys
sys.path.insert(0, ".")
from app import store, retrieval
from app.config import REFUSE_THRESHOLD

segs = [s for s in store.load_segments() if s["course"] == "lm"]
items = json.load(open("eval/testset.json"))
ok, scores = 0, []
for it in items:
    best = max(c for _, c in retrieval.search(it["q"], segs, 3, "vector"))
    scores.append(best)
    answered = best >= REFUSE_THRESHOLD
    ok += answered
    print(f"{'ANSWERED' if answered else 'REFUSED '}  {best:.3f}  {it['q']}")
print(f"\nGood questions answered: {ok}/{len(items)} = {ok/len(items):.0%}  (threshold {REFUSE_THRESHOLD})")
print(f"Lowest good score: {min(scores):.3f}")
