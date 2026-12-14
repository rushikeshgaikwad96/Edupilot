from contextlib import asynccontextmanager
import mimetypes
import os
import uuid, shutil
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, BackgroundTasks, HTTPException, Request, Depends
from fastapi.responses import FileResponse, RedirectResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from . import store, retrieval, llm, verify, extract, auth, quiz, insights, learner, transcribe as asr
from .config import UPLOAD_DIR, REFUSE_THRESHOLD


def bootstrap_faculty():
    """Optionally seed a faculty user from FACULTY_USER/FACULTY_PASS env vars (for cloud spaces)."""
    uname = os.getenv("FACULTY_USER", "").strip().lower()
    pw = os.getenv("FACULTY_PASS", "")
    if not uname or not pw or auth.get_user(uname):
        return False
    try:
        auth.create_user(uname, pw, "faculty")
        return True
    except ValueError:
        return False


@asynccontextmanager
async def _lifespan(_app):
    bootstrap_faculty()
    yield


app = FastAPI(title="EduPilot", lifespan=_lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
jobs = {}

AV = {".mp3", ".wav", ".m4a", ".mp4", ".mkv", ".webm", ".mov"}
MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".pdf": "application/pdf",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
FRONTEND = FRONTEND_DIR / "index.html"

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

@app.post("/auth/media-cookie")
def media_cookie(response: Response, user=Depends(auth.current_user)):
    """Issue a short-lived HttpOnly cookie scoped strictly to /media so URLs avoid query JWTs."""
    tok = auth.make_media_token(user, minutes=60)
    response.set_cookie(
        key="ep_media",
        value=tok,
        max_age=3600,
        httponly=True,
        samesite="lax",
        path="/media",
    )
    return {"ok": True}

@app.post("/auth/logout")
def auth_logout(response: Response):
    response.delete_cookie(key="ep_media", path="/media")
    return {"ok": True}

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

@app.get("/")
def root():
    return RedirectResponse(url="/app")

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/app")
def web_app():
    return FileResponse(FRONTEND)

@app.get("/app/styles.css")
def web_styles():
    return FileResponse(FRONTEND_DIR / "styles.css", media_type="text/css")

@app.get("/app/app.js")
def web_js():
    return FileResponse(FRONTEND_DIR / "app.js", media_type="application/javascript")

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
    ctype = MEDIA_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return StreamingResponse(chunks(), status_code=status, headers=headers, media_type=ctype)

@app.get("/lectures")
def lectures(user=Depends(auth.current_user)):
    seen, out = set(), []
    for s in store.load_segments():
        if s["file"] not in seen and auth.can_access(user, s["course"]):
            seen.add(s["file"])
            out.append({"course": s["course"], "file": s["file"], "kind": s.get("kind", "lecture")})
    return out


@app.delete("/lectures/{name}")
def delete_lecture(name: str, user=Depends(auth.staff_user)):
    fname = Path(name).name
    course = _course_of(fname)
    if course is None:
        raise HTTPException(404, "Material not found.")
    removed = store.delete_file(fname)
    (UPLOAD_DIR / fname).unlink(missing_ok=True)
    qc = quiz._db()
    try:
        with qc:
            qc.execute("DELETE FROM quiz_items WHERE file=?", (fname,))
    finally:
        qc.close()
    auth.audit(user, "delete_lecture", {"file": fname, "course": course, "removed_segments": removed})
    return {"ok": True, "removed_segments": removed}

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

class GeneralQuery(BaseModel):
    q: str
    course: str

EXTRA_LABEL = "General knowledge from an AI model. Not from your course. It may be wrong."

def _course_segs(course):
    return [s for s in store.load_segments() if s["course"] == course]

@app.post("/search")
def search(body: Query, user=Depends(auth.current_user)):
    _check_course(user, body.course)
    hits = retrieval.search(body.q, _course_segs(body.course), body.k, body.mode)
    return [{**s, "score": round(c, 3)} for s, c in hits]

def _not_found_resp(verified=False, removed=0):
    return {
        "answer": "Not found in course material. Please ask your faculty.",
        "found": False, "citations": [], "verified": verified, "removed": removed,
        "extra": None, "extra_label": EXTRA_LABEL, "can_try_general": True,
    }

@app.post("/ask")
def ask(body: Query, user=Depends(auth.current_user)):
    _check_course(user, body.course)
    hits = retrieval.search(body.q, _course_segs(body.course), body.k, body.mode)
    if not hits or max(c for _, c in hits) < REFUSE_THRESHOLD:
        auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": False})
        return _not_found_resp()
    sources = [s for s, _ in hits]
    answer, extra, mode = llm.answer_parts(body.q, sources)
    verified, removed = False, 0
    if answer.strip().startswith("NOT_FOUND") or not answer.strip():
        if extra:
            auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": True,
                                     "mode": mode, "verified": False, "removed": 0})
            return {"answer": "The lecture does not cover this.", "found": True, "citations": [],
                    "mode": mode, "verified": False, "removed": 0,
                    "extra": extra, "extra_label": EXTRA_LABEL}
        auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": False})
        return _not_found_resp()
    if mode == "llm":
        v = verify.verify(answer, sources)
        verified, removed = v["verified"], v["removed"]
        if verified:
            answer = v["answer"]
            if not answer.strip():
                if extra:
                    auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": True,
                                             "mode": mode, "verified": True, "removed": removed})
                    return {"answer": "The lecture does not cover this.", "found": True, "citations": [],
                            "mode": mode, "verified": True, "removed": removed,
                            "extra": extra, "extra_label": EXTRA_LABEL}
                auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": False, "removed": removed})
                return _not_found_resp(verified=True, removed=removed)
        else:
            mode = "unverified"
    cites = [{"n": i + 1, "file": s["file"], "kind": s["kind"],
              "start": s.get("start"), "end": s.get("end"),
              "slide": s.get("slide"), "page": s.get("page"),
              "text": s["text"]}
             for i, s in enumerate(sources)]
    auth.audit(user, "ask", {"course": body.course, "q": body.q, "found": True,
                             "mode": mode, "verified": verified, "removed": removed})
    return {"answer": answer, "found": True, "citations": cites,
            "mode": mode, "verified": verified, "removed": removed,
            "extra": extra, "extra_label": EXTRA_LABEL}

@app.post("/ask_general")
def ask_general(body: GeneralQuery, user=Depends(auth.current_user)):
    _check_course(user, body.course)
    extra, status = llm.answer_general(body.q)
    auth.audit(user, "ask_general", {"course": body.course, "q": body.q, "ok": extra is not None})
    if extra is None:
        msg = ("No AI model is configured, so general-knowledge answers are unavailable."
               if status == "none"
               else "The AI model is unavailable right now. Please try again later.")
        return {"extra": None, "extra_label": EXTRA_LABEL, "message": msg}
    return {"extra": extra, "extra_label": EXTRA_LABEL}


class QuizGen(BaseModel):
    course: str
    file: str = ""
    n: int = 3


class QuizAnswer(BaseModel):
    choice: int


def _check_course_and_file(user, course, file=""):
    _check_course(user, course)
    if file:
        fc = _course_of(file)
        if fc is None:
            raise HTTPException(404, "Lecture file not found.")
        _check_course(user, fc)
        if fc != course:
            raise HTTPException(404, "Lecture file not found in this course.")


@app.post("/quiz/generate")
def quiz_generate(body: QuizGen, user=Depends(auth.staff_user)):
    course, fname = body.course.strip(), body.file.strip()
    if fname and _course_of(fname) != course:
        raise HTTPException(404, "Lecture file not found in this course.")
    try:
        items = quiz.generate_items(course, fname, body.n, user["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    pending_n = sum(1 for it in items if it["status"] == "pending")
    rejected_n = len(items) - pending_n
    auth.audit(user, "quiz_generate", {"course": course, "file": fname, "n": body.n,
                                       "pending": pending_n, "rejected": rejected_n})
    return {"items": items, "pending": pending_n, "rejected": rejected_n}


@app.get("/quiz/pending")
def quiz_pending(course: str = "", user=Depends(auth.staff_user)):
    return quiz.list_pending(course.strip() or None)


@app.post("/quiz/{item_id}/approve")
def quiz_approve(item_id: int, user=Depends(auth.staff_user)):
    item = quiz.set_status(item_id, "approved")
    if not item:
        raise HTTPException(404, "Quiz item not found.")
    auth.audit(user, "quiz_approve", {"item_id": item_id, "course": item["course"]})
    return item


@app.post("/quiz/{item_id}/reject")
def quiz_reject(item_id: int, user=Depends(auth.staff_user)):
    item = quiz.set_status(item_id, "rejected")
    if not item:
        raise HTTPException(404, "Quiz item not found.")
    auth.audit(user, "quiz_reject", {"item_id": item_id, "course": item["course"]})
    return item


@app.get("/quiz/next")
def quiz_next(course: str, file: str = "", user=Depends(auth.current_user)):
    fname = file.strip()
    _check_course_and_file(user, course, fname)
    item = quiz.next_approved(course, user["username"], file=fname)
    if not item:
        msg = ("No approved questions for this lecture yet. Ask your faculty."
               if fname else "No approved questions yet. Ask your faculty.")
        return {"item": None, "message": msg}
    return {"item": item}


@app.post("/quiz/{item_id}/answer")
def quiz_answer(item_id: int, body: QuizAnswer, user=Depends(auth.current_user)):
    c = quiz._db()
    try:
        row = c.execute("SELECT course, status FROM quiz_items WHERE id=?", (item_id,)).fetchone()
    finally:
        c.close()
    if not row:
        raise HTTPException(404, "Quiz item not found.")
    _check_course(user, row["course"])
    if row["status"] != "approved":
        raise HTTPException(404, "Quiz item not found.")
    try:
        res = quiz.submit_answer(item_id, body.choice, user["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    concept = f"Quiz #{item_id}"
    with quiz._db() as qc:
        qrow = qc.execute("SELECT question FROM quiz_items WHERE id=?", (item_id,)).fetchone()
    qc.close()
    if qrow and qrow["question"]:
        concept = qrow["question"][:60]
    learner.record_review(
        user["username"], res["course"], concept, 4 if res["correct"] else 1,
        prompt=qrow["question"] if qrow else "", answer="", file=res["file"],
        start=res.get("start"), end=res.get("end"),
    )
    return res


@app.get("/flashcards")
def flashcards(course: str, file: str = "", user=Depends(auth.current_user)):
    fname = file.strip()
    _check_course_and_file(user, course, fname)
    return {"cards": quiz.build_flashcards(course, limit=10, file=fname)}


@app.get("/faculty/insights")
def faculty_insights(course: str = "", user=Depends(auth.staff_user)):
    return insights.summarize_audit(auth.AUDIT_FILE, course=course.strip())


class RevisionReview(BaseModel):
    course: str
    concept: str
    quality: int
    prompt: str = ""
    answer: str = ""
    file: str = ""
    start: float | None = None
    end: float | None = None


@app.post("/revision/review")
def revision_review(body: RevisionReview, user=Depends(auth.current_user)):
    course, fname = body.course.strip(), body.file.strip()
    _check_course_and_file(user, course, fname)
    try:
        return learner.record_review(
            user["username"], course, body.concept, body.quality,
            prompt=body.prompt, answer=body.answer, file=fname,
            start=body.start, end=body.end,
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/revision")
def revision(course: str = "", user=Depends(auth.current_user)):
    c = course.strip()
    if c:
        _check_course(user, c)
        return learner.get_revision(user["username"], course=c)
    allowed = None if user["role"] in auth.STAFF else set(user["courses"])
    return learner.get_revision(user["username"], allowed_courses=allowed)
