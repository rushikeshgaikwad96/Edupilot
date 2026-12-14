"""Vector, keyword (BM25) and hybrid (Reciprocal Rank Fusion) retrieval."""
from collections import OrderedDict
import hashlib
import re
import numpy as np
from rank_bm25 import BM25Okapi
from .config import EMBED_MODEL

_embedder = None
_cache = {"n": -1, "segs": None, "bm25": None, "emb": None}
_course_cache = OrderedDict()
_vec_cache = {}
_cache_embed_fn = None
_MAX_COURSES = 16
_MAX_VECS = 5000

def _tok(t):
    return re.findall(r"\w+", t.lower())

def embed(texts):
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        _embedder = SentenceTransformer(EMBED_MODEL)
    return np.asarray(_embedder.encode(texts, normalize_embeddings=True))

def _segs_key(segs):
    h = hashlib.sha256()
    for s in segs:
        h.update(f"{s.get('file', '')}|{s.get('start', '')}|{s.get('page', '')}|{s.get('slide', '')}|{s['text']}\n".encode())
    return (len(segs), h.hexdigest())

def _build(segs):
    global _cache_embed_fn
    if (_cache["n"] == -1 and _cache["segs"] is None) or _cache_embed_fn is not embed:
        _course_cache.clear()
        _vec_cache.clear()
        _cache_embed_fn = embed

    key = _segs_key(segs)
    if key in _course_cache:
        _course_cache.move_to_end(key)
        entry = _course_cache[key]
        _cache.update(n=len(segs), segs=segs, bm25=entry["bm25"], emb=entry["emb"])
        return

    texts = [s["text"] for s in segs]
    missing = [t for t in dict.fromkeys(texts) if t not in _vec_cache]
    if missing:
        vecs = embed(missing)
        if len(_vec_cache) + len(missing) > _MAX_VECS:
            _vec_cache.clear()
        for t, v in zip(missing, vecs):
            _vec_cache[t] = v

    emb = np.vstack([_vec_cache[t] for t in texts])
    bm25 = BM25Okapi([_tok(t) for t in texts])
    _course_cache[key] = {"bm25": bm25, "emb": emb}
    if len(_course_cache) > _MAX_COURSES:
        _course_cache.popitem(last=False)
    _cache.update(n=len(segs), segs=segs, bm25=bm25, emb=emb)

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
