"""Auth, role, course-permission, token validation, and login-lockout tests."""
import time
import jwt
from app import auth, main


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


# ---------- 1. Unenrolled student blocked from course endpoints ----------

def test_unenrolled_student_blocked_from_ask(client, seeded_env):
    r = client.post(
        "/ask",
        json={"q": "What is a stochastic parrot?", "course": seeded_env["course"]},
        headers=_headers(seeded_env["bob_token"]),
    )
    assert r.status_code == 403


def test_unenrolled_student_blocked_from_search(client, seeded_env):
    r = client.post(
        "/search",
        json={"q": "parrot", "course": seeded_env["course"]},
        headers=_headers(seeded_env["bob_token"]),
    )
    assert r.status_code == 403


def test_unenrolled_student_blocked_from_segments(client, seeded_env):
    r = client.get(
        f"/segments?file={seeded_env['file']}",
        headers=_headers(seeded_env["bob_token"]),
    )
    assert r.status_code == 403


def test_unenrolled_student_blocked_from_media(client, seeded_env):
    r_header = client.get(
        f"/media/{seeded_env['file']}",
        headers=_headers(seeded_env["bob_token"]),
    )
    assert r_header.status_code == 403

    r_query = client.get(
        f"/media/{seeded_env['file']}?token={seeded_env['bob_token']}",
    )
    assert r_query.status_code == 403


def test_enrolled_student_allowed_on_course_endpoints(client, seeded_env):
    h = _headers(seeded_env["alice_token"])
    r_search = client.post("/search", json={"q": "parrot", "course": "lm"}, headers=h)
    assert r_search.status_code == 200
    assert len(r_search.json()) == 1

    r_ask = client.post("/ask", json={"q": "What is a stochastic parrot?", "course": "lm"}, headers=h)
    assert r_ask.status_code == 200
    assert r_ask.json()["found"] is True

    r_seg = client.get(f"/segments?file={seeded_env['file']}", headers=h)
    assert r_seg.status_code == 200
    assert len(r_seg.json()) == 1

    r_media = client.get(f"/media/{seeded_env['file']}?token={seeded_env['alice_token']}")
    assert r_media.status_code == 200
    assert r_media.content == b"0123456789abcdef"


# ---------- 2. Students cannot upload or enrol ----------

def test_student_cannot_upload(client, seeded_env):
    r = client.post(
        "/upload",
        data={"course": "lm", "glossary": ""},
        files={"file": ("notes.pdf", b"%PDF-1.4 fake", "application/pdf")},
        headers=_headers(seeded_env["alice_token"]),
    )
    assert r.status_code == 403


def test_student_cannot_enroll(client, seeded_env):
    r = client.post(
        "/enroll",
        json={"username": "bob", "course": "lm"},
        headers=_headers(seeded_env["alice_token"]),
    )
    assert r.status_code == 403


def test_faculty_can_enroll_and_upload(client, seeded_env, monkeypatch):
    r_enroll = client.post(
        "/enroll",
        json={"username": "bob", "course": "lm"},
        headers=_headers(seeded_env["faculty_token"]),
    )
    assert r_enroll.status_code == 200
    assert "lm" in auth.get_user("bob")["courses"]

    # Skip running real Whisper/PDF extraction in this permission test.
    monkeypatch.setattr(main, "_process", lambda *args, **kwargs: None)
    r_upload = client.post(
        "/upload",
        data={"course": "lm", "glossary": ""},
        files={"file": ("slides.pdf", b"%PDF-1.4 fake", "application/pdf")},
        headers=_headers(seeded_env["faculty_token"]),
    )
    assert r_upload.status_code == 200
    assert "job_id" in r_upload.json()


# ---------- 3. Forged, tampered, and expired tokens rejected ----------

def test_missing_token_rejected(client, seeded_env):
    assert client.get("/me").status_code == 401
    assert client.post("/ask", json={"q": "hi", "course": "lm"}).status_code == 401
    assert client.get(f"/media/{seeded_env['file']}").status_code == 401


def test_forged_token_rejected(client):
    forged = jwt.encode(
        {"sub": "alice", "role": "faculty", "exp": int(time.time()) + 3600},
        "wrong-secret-key-at-least-32-bytes!",
        algorithm="HS256",
    )
    r = client.get("/me", headers=_headers(forged))
    assert r.status_code == 401


def test_tampered_token_rejected(client, seeded_env):
    valid = seeded_env["alice_token"]
    header, payload, sig = valid.split(".")
    # Flip a character in the signature
    bad_sig = ("A" if sig[0] != "A" else "B") + sig[1:]
    tampered = f"{header}.{payload}.{bad_sig}"
    assert client.get("/me", headers=_headers(tampered)).status_code == 401

    # Also test payload tampering (changing a character while keeping old signature)
    bad_payload = ("A" if payload[0] != "A" else "B") + payload[1:]
    tampered_payload = f"{header}.{bad_payload}.{sig}"
    assert client.get("/me", headers=_headers(tampered_payload)).status_code == 401


def test_expired_token_rejected(client, seeded_env):
    expired = jwt.encode(
        {"sub": "alice", "role": "student", "exp": int(time.time()) - 60},
        auth.SECRET,
        algorithm="HS256",
    )
    r = client.get("/me", headers=_headers(expired))
    assert r.status_code == 401


# ---------- 4. Login lockout ----------

def test_login_lockout_after_five_failures(client, seeded_env):
    for _ in range(5):
        r = client.post("/auth/login", json={"username": "alice", "password": "WrongPassword"})
        assert r.status_code == 401

    # 6th attempt is locked out even with the correct password.
    r_locked = client.post("/auth/login", json={"username": "alice", "password": "StudentPass1"})
    assert r_locked.status_code == 429

    # Another user is unaffected by alice's lockout.
    r_bob = client.post("/auth/login", json={"username": "bob", "password": "StudentPass1"})
    assert r_bob.status_code == 200


def test_frontend_split_files_served(client):
    assert client.get("/health").json() == {"status": "ok"}
    r_root = client.get("/", follow_redirects=False)
    assert r_root.status_code in (302, 307)
    assert r_root.headers["location"] == "/app"
    assert client.get("/app").status_code == 200
    assert client.get("/app/styles.css").status_code == 200
    assert client.get("/app/app.js").status_code == 200


def test_bootstrap_faculty_seeds_once_from_env(monkeypatch):
    monkeypatch.setenv("FACULTY_USER", "hf_prof")
    monkeypatch.setenv("FACULTY_PASS", "StrongPass9")
    assert main.bootstrap_faculty() is True
    u = auth.get_user("hf_prof")
    assert u is not None and u["role"] == "faculty"
    # Second call is a safe no-op.
    assert main.bootstrap_faculty() is False
