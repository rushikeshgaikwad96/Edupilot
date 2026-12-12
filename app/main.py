import uuid, shutil
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException, Request, Depends
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from . import store, retrieval, llm, extract, auth, transcribe as asr
from .config import UPLOAD_DIR, REFUSE_THRESHOLD

app = FastAPI(title="EduPilot")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
jobs = {}

AV = {".mp3", ".wav", ".m4a", ".mp4", ".mkv", ".webm", ".mov"}
FRONTEND = Path(__file__).resolve().parent.parent / "frontend" / "index.html"

def _process(job_id, path: Path, course, glossary):
    try:
        jobs[job_id] = "processing"
        ext = path.suffix.lower()
        meta = {"course": course, "file": path.name}
        if ext in AV:
            raw = asr.transcribe(path, glossary)
            segs = [{**meta, "kind": "lecture", **s} for s in asr.merge_segments(raw)]
        elif ext == ".pdf":
            segs = [{**meta, "kind": "pdf", **s} for s in extract.extract_pdf(path)]
        elif ext == ".pptx":
            segs = [{**meta, "kind": "slide", **s} for s in extract.extract_pptx(path)]
        else:
            raise ValueError("unsupported file type")
        if not segs:
            raise ValueError("no readable text found. If this is a scanned or photographed file it needs OCR, which is not built yet.")
        store.add_segments(segs)
        jobs[job_id] = f"done: {len(segs)} segments"
    except Exception as e:
        jobs[job_id] = f"failed: {e}"

class Credentials(BaseModel):
    username: str
    password: str

class Enrol(BaseModel):
    username: str
    course: str

@app.post("/auth/register")
def register(body: Credentials):
    """Self sign-up always makes a student with no courses. Faculty enrol them."""
    try:
        auth.create_user(body.username.strip().lower(), body.password, "student")
    except ValueError as e:
        raise HTTPException(400, str(e))
    auth.audit(body.username, "register")
    return {"ok": True}

@app.post("/auth/login")
def login(body: Credentials):
    user = auth.verify_login(body.username.strip().lower(), body.password)
    if not user:
        auth.audit(body.username, "login_failed")
        raise HTTPException(401, "Wrong username or password.")
    auth.audit(user, "login")
    return {"access_token": auth.make_token(user), "role": user["role"], "username": user["username"]}

@app.get("/me")
def me(user=Depends(auth.current_user)):
    return user

@app.post("/enroll")
def enroll(body: Enrol, user=Depends(auth.staff_user)):
    try:
        auth.enroll(body.username.strip().lower(), body.course.strip())
    except ValueError as e:
        raise HTTPException(400, str(e))
    auth.audit(user, "enroll", {"student": body.username, "course": body.course})
    return {"ok": True}

def _course_of(file):
    for s in store.load_segments():
        if s["file"] == file:
            return s["course"]
    return None

def _check_course(user, course):
    if not auth.can_access(user, course):
        auth.audit(user, "denied", {"course": course})
        raise HTTPException(403, "You are not enrolled in this course.")

@app.get("/app")
def web_app():
    return FileResponse(FRONTEND)

@app.get("/media/{name}")
def media(name: str, request: Request, user=Depends(auth.current_user_media)):
    """Serve the video with Range support so the player can jump to any time."""
    course = _course_of(Path(name).name)
    if course is None:
        raise HTTPException(404)
    _check_course(user, course)
    path = UPLOAD_DIR / Path(name).name
    if not path.exists():
        raise HTTPException(404)
    size = path.stat().st_size
    start, end, status = 0, size - 1, 200
    rng = request.headers.get("range")
    if rng and rng.startswith("bytes="):
        a, _, b = rng[6:].partition("-")
        start = int(a) if a else 0
        end = int(b) if b else size - 1
        end = min(end, size - 1)
        status = 206
    length = end - start + 1

    def chunks():
        with path.open("rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                data = f.read(min(1 << 20, left))
                if not data:
                    break
                left -= len(data)
                yield data

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(length)}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    ctype = "audio/mpeg" if path.suffix.lower() == ".mp3" else "video/mp4"
    return StreamingResponse(chunks(), status_code=status, headers=headers, media_type=ctype)

@app.get("/lectures")
def lectures(user=Depends(auth.current_user)):
    seen, out = set(), []
    for s in store.load_segments():
        if s["kind"] == "lecture" and s["file"] not in seen and auth.can_access(user, s["course"]):
            seen.add(s["file"])
            out.append({"course": s["course"], "file": s["file"]})
    return out

@app.post("/upload")
async def upload(bg: BackgroundTasks, file: UploadFile = File(...),
                 course: str = Form(...), glossary: str = Form(""), user=Depends(auth.staff_user)):
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{Path(file.filename).name}"
    with dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    job_id = uuid.uuid4().hex[:8]
    jobs[job_id] = "queued"
    bg.add_task(_process, job_id, dest, course, glossary or None)
    auth.audit(user, "upload", {"file": dest.name, "course": course})
    return {"job_id": job_id}

@app.get("/jobs/{job_id}")
def job(job_id: str, user=Depends(auth.staff_user)):
    if job_id not in jobs:
        raise HTTPException(404)
    return {"status": jobs[job_id]}

@app.get("/segments")
def segments(file: str, user=Depends(auth.current_user)):
    """For the transcript panel next to the player."""
    course = _course_of(file)
    if course is None:
        raise HTTPException(404)
    _check_course(user, course)
    return [s for s in store.load_segments() if s["file"] == file]

class Query(BaseModel):
    q: str
    course: str
    k: int = 5
    mode: str = "hybrid"   # vector | bm25 | hybrid

def _course_segs(course):
    return [s for s in store.load_segments() if s["course"] == course]

@app.post("/search")
def search(body: Query, user=Depends(auth.current_user)):
    _check_course(user, body.course)
    hits = retrieval.search(body.q, _course_segs(body.course), body.k, body.mode)
    return [{**s, "score": round(c, 3)} for s, c in hits]

@app.post("/ask")
def ask(body: Query, user=Depends(auth.current_user)):
    _check_course(user, body.course)
    hits = retrieval.search(body.q, _course_segs(body.course), body.k, body.mode)
    if not hits or max(c for _, c in hits) < REFUSE_THRESHOLD:
        auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": False})
        return {"answer": "Not found in course material. Please ask your faculty.",
                "found": False, "citations": []}
    sources = [s for s, _ in hits]
    answer = llm.generate(body.q, sources)
    if answer.strip().startswith("NOT_FOUND") or not answer.strip():
        auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": False})
        return {"answer": "Not found in course material. Please ask your faculty.",
                "found": False, "citations": []}
    cites = [{"n": i + 1, "file": s["file"], "kind": s["kind"],
              "start": s.get("start"), "end": s.get("end"),
              "slide": s.get("slide"), "page": s.get("page")}
             for i, s in enumerate(sources)]
    auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": True})
    return {"answer": answer, "found": True, "citations": cites}
