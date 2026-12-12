"""Vector, keyword (BM25) and hybrid (Reciprocal Rank Fusion) retrieval."""
import re
import numpy as np
from rank_bm25 import BM25Okapi
from .config import EMBED_MODEL

_embedder = None
_cache = {"n": -1, "segs": None, "bm25": None, "emb": None}

def _tok(t):
    return re.findall(r"\w+", t.lower())

def embed(texts):
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        _embedder = SentenceTransformer(EMBED_MODEL)
    return np.asarray(_embedder.encode(texts, normalize_embeddings=True))

def _build(segs):
    if _cache["n"] == len(segs) and _cache["segs"] is segs:
        return
    _cache.update(n=len(segs), segs=segs,
                  bm25=BM25Okapi([_tok(s["text"]) for s in segs]),
                  emb=embed([s["text"] for s in segs]))

def search(query, segs, k=5, mode="hybrid"):
    """Return [(segment, vector_cosine)] best first. Cosine is kept for refusal thresholding."""
    if not segs:
        return []
    _build(segs)
    q = embed([query])[0]
    cos = _cache["emb"] @ q
    vec_rank = list(np.argsort(-cos))
    kw = _cache["bm25"].get_scores(_tok(query))
    kw_rank = list(np.argsort(-kw))
    if mode == "vector":
        order = vec_rank
    elif mode == "bm25":
        order = kw_rank
    else:  # RRF
        score = {}
        for ranking in (vec_rank, kw_rank):
            for r, i in enumerate(ranking):
                score[i] = score.get(i, 0) + 1 / (60 + r + 1)
        order = sorted(score, key=score.get, reverse=True)
    return [(segs[i], float(cos[i])) for i in order[:k]]
