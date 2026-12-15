"""Tests for per-course retrieval caching, cloud fallbacks, media MIME types, and HttpOnly media cookie auth."""
import builtins
import numpy as np
import pytest
from app import auth, config, retrieval, store, transcribe


def _h(token):
    return {"Authorization": f"Bearer {token}"}


def test_retrieval_caches_across_new_segment_lists_and_courses(monkeypatch):
    calls = []

    def counting_embed(texts):
        calls.append(list(texts))
        return np.ones((len(texts), 3), dtype=float) / np.sqrt(3.0)

    monkeypatch.setattr(retrieval, "embed", counting_embed)

    lm_segs = [
        {"course": "lm", "file": "a.mp4", "start": 0, "text": "alpha segment"},
        {"course": "lm", "file": "a.mp4", "start": 10, "text": "beta segment"},
    ]
    bio_segs = [
        {"course": "bio", "file": "b.mp4", "start": 0, "text": "cell division"},
    ]

    # First search on lm embeds 2 segments + 1 query.
    retrieval.search("alpha", list(lm_segs), k=2, mode="hybrid")
    assert len(calls) == 2
    assert calls[0] == ["alpha segment", "beta segment"]

    # Second search with a brand-new list copy hits the course cache (only embeds query).
    retrieval.search("beta", [dict(s) for s in lm_segs], k=2, mode="hybrid")
    assert len(calls) == 3
    assert calls[2] == ["beta"]

    # Switch to bio, then back to lm: lm stays cached so no segment re-embedding happens.
    retrieval.search("cell", list(bio_segs), k=1, mode="hybrid")
    assert len(calls) == 5
    retrieval.search("alpha", list(lm_segs), k=2, mode="hybrid")
    assert len(calls) == 6
    assert calls[5] == ["alpha"]

    # Adding one new segment to lm only embeds the new text, reusing cached vectors.
    lm_plus = lm_segs + [{"course": "lm", "file": "a.mp4", "start": 20, "text": "gamma segment"}]
    retrieval.search("gamma", lm_plus, k=2, mode="hybrid")
    assert calls[6] == ["gamma segment"]
    assert calls[7] == ["gamma"]


def test_media_mime_types_for_pdf_pptx_mp3_mp4(client, seeded_env):
    files = {
        "notes.pdf": ("application/pdf", b"%PDF-1.4\n%test\n"),
        "deck.pptx": (
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            b"PK\x03\x04",
        ),
        "audio.mp3": ("audio/mpeg", b"ID3test"),
    }
    segs = []
    for name, (_, data) in files.items():
        (config.UPLOAD_DIR / name).write_bytes(data)
        segs.append({"course": "lm", "file": name, "kind": "pdf", "page": 1, "text": "sample text"})
    store.add_segments(segs)

    h = _h(seeded_env["alice_token"])
    assert client.get(f"/media/{seeded_env['file']}", headers=h).headers["content-type"].startswith("video/mp4")
    for name, (expected_mime, _) in files.items():
        r = client.get(f"/media/{name}", headers=h)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith(expected_mime)


def test_media_cookie_allows_enrolled_blocks_unenrolled_and_cannot_call_api(client, seeded_env):
    assert client.post("/auth/media-cookie").status_code == 401

    # Unenrolled student gets a media cookie, but course permission still returns 403.
    r_bob = client.post("/auth/media-cookie", headers=_h(seeded_env["bob_token"]))
    assert r_bob.status_code == 200
    assert client.get(f"/media/{seeded_env['file']}").status_code == 403

    # A media-purpose token cannot be used as a Bearer token on API routes.
    media_tok = auth.make_media_token({"username": "alice"})
    assert client.get("/me", headers=_h(media_tok)).status_code == 401
    assert client.post("/ask", json={"q": "parrot", "course": "lm"}, headers=_h(media_tok)).status_code == 401

    # Enrolled student's HttpOnly media cookie authorizes /media without ?token= in URL.
    r_alice = client.post("/auth/media-cookie", headers=_h(seeded_env["alice_token"]))
    assert r_alice.status_code == 200
    assert "ep_media" in r_alice.cookies
    r_stream = client.get(f"/media/{seeded_env['file']}")
    assert r_stream.status_code == 200
    assert r_stream.content == b"0123456789abcdef"

    # Logout clears the media cookie.
    client.post("/auth/logout")
    assert client.get(f"/media/{seeded_env['file']}").status_code == 401


def test_retrieval_falls_back_to_bm25_when_embeddings_missing(monkeypatch):
    def missing_embed(texts):
        raise ModuleNotFoundError("No module named 'sentence_transformers'")

    monkeypatch.setattr(retrieval, "embed", missing_embed)
    segs = [
        {"course": "lm", "file": "notes.pdf", "page": 1, "text": "A stochastic parrot repeats language patterns without understanding."},
        {"course": "lm", "file": "notes.pdf", "page": 2, "text": "Temperature controls randomness in token sampling."},
    ]
    good_hits = retrieval.search("stochastic parrot", segs, k=2, mode="hybrid")
    assert len(good_hits) == 2
    assert "stochastic parrot" in good_hits[0][0]["text"].lower()
    assert good_hits[0][1] >= 0.55

    off_topic = retrieval.search("Explain the rules of chess", segs, k=2, mode="hybrid")
    assert max(score for _, score in off_topic) < 0.55


def test_transcribe_gives_clear_error_without_faster_whisper(monkeypatch):
    monkeypatch.setattr(transcribe, "_model", None)
    real_import = builtins.__import__

    def no_whisper(name, *args, **kwargs):
        if name == "faster_whisper":
            raise ModuleNotFoundError("No module named 'faster_whisper'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_whisper)
    with pytest.raises(RuntimeError, match="PDF or PPTX"):
        transcribe.transcribe("dummy.mp4")


def test_transcribe_uses_groq_whisper_fallback_when_local_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(transcribe, "_model", None)
    real_import = builtins.__import__

    def no_whisper(name, *args, **kwargs):
        if name == "faster_whisper":
            raise ModuleNotFoundError("No module named 'faster_whisper'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_whisper)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_only")

    clip = tmp_path / "lec.mp4"
    clip.write_bytes(b"fake-video-bytes")

    seen = {}

    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "segments": [
                    {"start": 0.0, "end": 4.5, "text": " Welcome to EduPilot. "},
                    {"start": 4.5, "end": 9.0, "text": " Today we study APIs. "},
                ]
            }

    def fake_post(url, **kwargs):
        # Verify real httpx multipart encoding succeeds without TypeError (no network).
        encoded = transcribe.httpx.Request("POST", url, data=kwargs["data"], files=kwargs["files"]).read()
        assert b'name="model"' in encoded
        seen["url"] = url
        seen["data"] = dict(kwargs["data"])
        return FakeResp()

    monkeypatch.setattr(transcribe.httpx, "post", fake_post)
    out = transcribe.transcribe(clip, glossary_prompt="API, REST")
    assert seen["url"] == transcribe.GROQ_ASR_URL
    assert seen["data"]["response_format"] == "verbose_json"
    assert seen["data"]["prompt"] == "API, REST"
    assert out == [
        {"start": 0.0, "end": 4.5, "text": "Welcome to EduPilot."},
        {"start": 4.5, "end": 9.0, "text": "Today we study APIs."},
    ]

    # Setting WHISPER_PROVIDER=local prevents cloud fallback cleanly.
    monkeypatch.setenv("WHISPER_PROVIDER", "local")
    with pytest.raises(RuntimeError, match="PDF or PPTX"):
        transcribe.transcribe(clip)

    # Over-limit file (> 25 MB) is rejected before any network call.
    monkeypatch.setenv("WHISPER_PROVIDER", "groq")
    monkeypatch.setattr(transcribe, "GROQ_MAX_BYTES", 4)
    monkeypatch.setattr(transcribe.httpx, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not upload")))
    with pytest.raises(RuntimeError, match="25 MB"):
        transcribe.transcribe(clip)
