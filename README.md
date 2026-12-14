# EduPilot

AI learning copilot for course lectures, slides, and PDFs. Students ask questions and get short extractive answers with citations (lecture timestamp, slide, or page) — or `"Not found in course material"` when the answer is not in the course.

## Setup and Run

Create and activate a virtual environment:

```powershell
# Windows (PowerShell)
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# macOS / Linux
python -m venv .venv
source .venv/bin/activate
```

Install dependencies and create a faculty account:

```powershell
pip install -r requirements.txt
python -m app.create_user faculty1 StrongPass1 faculty
uvicorn app.main:app --reload
```

- Web app: http://localhost:8000/app
- API docs: http://localhost:8000/docs
- Default answer mode without an API key is `extractive` (free, CPU-only). To use Groq, copy `.env.example` to `.env` and set `GROQ_API_KEY`.
- Optional `.env` setting: `ANSWER_LANGUAGE=English` forces all answers into that language; leave it empty to match the language of the student's question.

## Roles and API Flow
- `POST /auth/register` and `POST /auth/login` (students self-register; faculty/admin accounts are created via `app.create_user`).
- `POST /enroll` (faculty/admin): enroll a student into a course.
- `POST /upload` (faculty/admin): upload audio/video, PDF, or PPTX (`job_id` -> `GET /jobs/{job_id}`).
- `POST /search` and `POST /ask`: search or ask questions within an enrolled course (`/ask` returns verified lecture-grounded answers with citations, plus an optional clearly labelled `extra` general-knowledge section when an LLM is configured).
- `POST /ask_general`: optional general-knowledge answer (question only, no lecture sources) for enrolled students when course material does not cover a topic.
- `GET /segments?file=<name>` and `GET /media/{name}`: transcript and video streaming for enrolled students.

## Tests
Install dev dependencies (kept separate from app dependencies) and run `pytest`:

```powershell
pip install -r requirements-dev.txt
pytest
```

Tests run against a temporary `DATA_DIR` and stubbed embeddings so they never touch `data/` or download models.

## Evaluate
```powershell
python eval/recall.py eval/testset.json
python eval/refusal.py
python eval/false_refusal.py
python eval/wer_compare.py
```

## Safety & Current Limits
- **Never commit `data/` or secrets** (`users.db`, `segments.json`, `audit.log`, `uploads/`, `secret.key`, `.env`). These are listed in `.gitignore`.
- Scanned/photographed PDFs have no extractable text yet (no OCR).
- Course-level permissions only; local development runs over plain HTTP with JSON/SQLite storage.
