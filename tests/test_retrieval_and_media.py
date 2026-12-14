"""Tests for per-course retrieval caching, media MIME types, and HttpOnly media cookie auth."""
import numpy as np
from app import auth, config, retrieval, store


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
