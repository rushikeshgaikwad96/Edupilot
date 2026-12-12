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
- Default answer mode is `LLM_PROVIDER=extractive` (free, CPU-only, no API key needed).

## Roles and API Flow
- `POST /auth/register` and `POST /auth/login` (students self-register; faculty/admin accounts are created via `app.create_user`).
- `POST /enroll` (faculty/admin): enroll a student into a course.
- `POST /upload` (faculty/admin): upload audio/video, PDF, or PPTX (`job_id` -> `GET /jobs/{job_id}`).
- `POST /search` and `POST /ask`: search or ask questions within an enrolled course.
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
