"""Users, passwords, login tokens (JWT), roles, course access and audit log."""
import hashlib, hmac, json, os, re, secrets, sqlite3, threading, time
from datetime import datetime, timezone
import jwt
from fastapi import HTTPException, Request
from .config import DATA_DIR

DB = DATA_DIR / "users.db"
KEY_FILE = DATA_DIR / "secret.key"
AUDIT_FILE = DATA_DIR / "audit.log"
TOKEN_HOURS = 8
STAFF = {"faculty", "admin"}
_lock = threading.Lock()
_failures = {}   # username -> list of recent failed-login times

def _secret():
    if os.getenv("EDUPILOT_SECRET"):
        return os.environ["EDUPILOT_SECRET"]
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_hex(32))
    return KEY_FILE.read_text().strip()

SECRET = _secret()

def _db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS users (username TEXT PRIMARY KEY, pw TEXT NOT NULL, "
              "role TEXT NOT NULL, courses TEXT NOT NULL DEFAULT '')")
    return c

# ---------- passwords ----------
def hash_pw(pw):
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return salt.hex() + "$" + h.hex()

def check_pw(pw, stored):
    salt, h = stored.split("$")
    test = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
    return hmac.compare_digest(test.hex(), h)

# ---------- users ----------
def _row(r):
    return {"username": r["username"], "role": r["role"],
            "courses": [c for c in r["courses"].split(",") if c]}

def get_user(username):
    with _db() as c:
        r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    return _row(r) if r else None

def create_user(username, password, role="student", courses=""):
    if not re.fullmatch(r"[a-z0-9_.]{3,30}", username):
        raise ValueError("Username must be 3-30 characters: lowercase letters, digits, _ or .")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    if role not in {"student", "faculty", "admin"}:
        raise ValueError("Role must be student, faculty or admin.")
    try:
        with _db() as c:
            c.execute("INSERT INTO users VALUES (?,?,?,?)", (username, hash_pw(password), role, courses))
    except sqlite3.IntegrityError:
        raise ValueError("That username is taken.")

def enroll(username, course):
    u = get_user(username)
    if not u:
        raise ValueError("No such user.")
    if u["role"] != "student":
        raise ValueError("Only students need enrolling. Faculty and admins see all courses.")
    courses = sorted(set(u["courses"]) | {course})
    with _db() as c:
        c.execute("UPDATE users SET courses=? WHERE username=?", (",".join(courses), username))

def verify_login(username, password):
    now = time.time()
    recent = [t for t in _failures.get(username, []) if now - t < 300]
    if len(recent) >= 5:
        raise HTTPException(429, "Too many failed attempts. Wait 5 minutes and try again.")
    with _db() as c:
        r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not r or not check_pw(password, r["pw"]):
        _failures[username] = recent + [now]
        return None
    _failures.pop(username, None)
    return _row(r)

# ---------- tokens ----------
def make_token(user):
    return jwt.encode({"sub": user["username"], "role": user["role"],
                       "exp": int(time.time()) + TOKEN_HOURS * 3600}, SECRET, algorithm="HS256")

def make_media_token(user, minutes=60):
    return jwt.encode({"sub": user["username"], "purpose": "media",
                       "exp": int(time.time()) + minutes * 60}, SECRET, algorithm="HS256")

def _user_from_token(token, allow_media=False):
    try:
        data = jwt.decode(token, SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Please log in again.")
    if not allow_media and data.get("purpose") == "media":
        raise HTTPException(401, "Please log in again.")
    user = get_user(data["sub"])      # fresh from the database, so enrolment changes apply at once
    if not user:
        raise HTTPException(401, "Please log in again.")
    return user

def current_user(request: Request):
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(401, "Please log in.")
    return _user_from_token(auth[7:])

def current_user_media(request: Request):
    """The video tag cannot send headers, so media accepts Bearer, ?token=, or HttpOnly media cookie."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return _user_from_token(auth[7:])
    qtok = request.query_params.get("token", "")
    if qtok:
        return _user_from_token(qtok)
    ctok = request.cookies.get("ep_media", "")
    if ctok:
        return _user_from_token(ctok, allow_media=True)
    raise HTTPException(401, "Please log in.")

def staff_user(request: Request):
    user = current_user(request)
    if user["role"] not in STAFF:
        raise HTTPException(403, "Only faculty can do this.")
    return user

def can_access(user, course):
    return user["role"] in STAFF or course in user["courses"]

# ---------- audit log ----------
def audit(user, action, detail=None):
    name = user["username"] if isinstance(user, dict) else str(user)
    role = user["role"] if isinstance(user, dict) else "-"
    line = json.dumps({"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "user": name, "role": role, "action": action, "detail": detail or {}})
    with _lock:
        with AUDIT_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
