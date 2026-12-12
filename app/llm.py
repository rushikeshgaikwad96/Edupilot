"""One interface for hosted (Anthropic) and local (Ollama) models, for RQ5."""
import re
import httpx
from . import config as C

SYSTEM = (
    "You are a course assistant. Answer ONLY from the numbered sources. "
    "Cite sources like [1] after each claim. Keep it under 120 words. "
    "If the sources do not contain the answer, reply exactly: NOT_FOUND"
)

def _format(sources):
    lines = []
    for n, s in enumerate(sources, 1):
        lines.append(f"[{n}] {s['text']}")
    return "\n\n".join(lines)

def _words(t):
    return set(re.findall(r"\w+", t.lower())) - {"the","a","an","is","of","to","and","in","what","how","where","does","do","why","explain","we","i","you","it","this","that","can","are","be","for","on","with","by","our","us"}

def extractive(question, sources):
    """Free mode, no AI model: pick the sentences that share the most words with the question."""
    qw = _words(question)
    scored = []
    for n, s in enumerate(sources[:3], 1):
        for sent in re.split(r"(?<=[.!?])\s+", s["text"]):
            scored.append((len(qw & _words(sent)), n, sent.strip()))
    ranked = sorted(scored, key=lambda x: -x[0])
    top = ranked[0][0] if ranked else 0
    # keep only sentences that match clearly better than a single shared word
    best = [x for x in ranked[:3] if x[0] > top / 2]
    best = sorted(best, key=lambda x: x[1])
    return " ".join(f"{sent} [{n}]" for sc, n, sent in best if sent and sc > 0)

def generate(question, sources):
    if C.LLM_PROVIDER == "extractive":
        return extractive(question, sources)
    user = f"Sources:\n{_format(sources)}\n\nQuestion: {question}"
    if C.LLM_PROVIDER == "ollama":
        r = httpx.post(f"{C.OLLAMA_URL}/api/chat", timeout=120, json={
            "model": C.LLM_MODEL, "stream": False,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": user}]})
        r.raise_for_status()
        return r.json()["message"]["content"].strip()
    r = httpx.post("https://api.anthropic.com/v1/messages", timeout=60,
        headers={"x-api-key": C.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"},
        json={"model": C.LLM_MODEL, "max_tokens": 400, "system": SYSTEM,
              "messages": [{"role": "user", "content": user}]})
    r.raise_for_status()
    return r.json()["content"][0]["text"].strip()
