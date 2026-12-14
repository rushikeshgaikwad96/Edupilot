"""Tests for concurrent segment storage and PDF upload job outcomes."""
import threading
from types import SimpleNamespace
import fitz
from app import extract, store


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _make_pdf(text=None):
    doc = fitz.open()
    page = doc.new_page()
    if text:
        page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_store_concurrent_reads_and_writes():
    writers, writes_each = 4, 10
    readers, reads_each = 4, 25
    barrier = threading.Barrier(writers + readers)
    errors = []

    def writer(worker_id):
        try:
            barrier.wait(timeout=5)
            for i in range(writes_each):
                store.add_segments([
                    {
                        "course": "lm",
                        "file": "concurrent.mp4",
                        "kind": "lecture",
                        "start": float(i),
                        "end": float(i + 1),
                        "text": f"worker {worker_id} segment {i}",
                    }
                ])
        except Exception as exc:  # pragma: no cover - captured for assertion
            errors.append(exc)

    def reader():
        try:
            barrier.wait(timeout=5)
            for _ in range(reads_each):
                segs = store.load_segments()
                assert isinstance(segs, list)
        except Exception as exc:  # pragma: no cover - captured for assertion
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(w,)) for w in range(writers)]
    threads += [threading.Thread(target=reader) for _ in range(readers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert errors == []
    final_segs = store.load_segments()
    expected_total = writers * writes_each
    assert len(final_segs) == expected_total
    assert [s["id"] for s in final_segs] == list(range(expected_total))


def test_upload_empty_pdf_fails_with_no_readable_text(client, seeded_env):
    pdf_bytes = _make_pdf(text=None)
    r = client.post(
        "/upload",
        data={"course": "lm", "glossary": ""},
        files={"file": ("scanned.pdf", pdf_bytes, "application/pdf")},
        headers=_headers(seeded_env["faculty_token"]),
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]

    r_job = client.get(f"/jobs/{job_id}", headers=_headers(seeded_env["faculty_token"]))
    assert r_job.status_code == 200
    assert r_job.json()["status"].startswith("failed: no readable text found")


def test_upload_text_pdf_succeeds_with_done(client, seeded_env):
    pdf_bytes = _make_pdf(text="Backpropagation computes gradients using the chain rule.")
    r = client.post(
        "/upload",
        data={"course": "lm", "glossary": ""},
        files={"file": ("notes.pdf", pdf_bytes, "application/pdf")},
        headers=_headers(seeded_env["faculty_token"]),
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]

    r_job = client.get(f"/jobs/{job_id}", headers=_headers(seeded_env["faculty_token"]))
    assert r_job.status_code == 200
    assert r_job.json()["status"].startswith("done")

    pdf_segs = [s for s in store.load_segments() if s["kind"] == "pdf"]
    assert len(pdf_segs) == 1
    assert "Backpropagation" in pdf_segs[0]["text"]

    # Uploaded PDF is returned in /lectures with kind="pdf"
    lecs = client.get("/lectures", headers=_headers(seeded_env["alice_token"])).json()
    pdf_item = [l for l in lecs if l["file"].endswith("_notes.pdf")]
    assert len(pdf_item) == 1 and pdf_item[0]["kind"] == "pdf"

    # Student cannot delete; faculty can delete (and unknown file gives 404)
    fname = pdf_item[0]["file"]
    assert client.delete(f"/lectures/{fname}", headers=_headers(seeded_env["alice_token"])).status_code == 403
    assert client.delete("/lectures/missing.pdf", headers=_headers(seeded_env["faculty_token"])).status_code == 404
    r_del = client.delete(f"/lectures/{fname}", headers=_headers(seeded_env["faculty_token"]))
    assert r_del.status_code == 200 and r_del.json()["removed_segments"] == 1
    assert all(s["file"] != fname for s in store.load_segments())


def test_upload_scanned_pdf_uses_ocr_when_tesseract_present(client, seeded_env, monkeypatch):
    monkeypatch.setattr(extract.shutil, "which", lambda name: "tesseract")
    monkeypatch.setattr(
        extract.subprocess,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=b"Scanned lecture OCR text about transformers."),
    )
    pdf_bytes = _make_pdf(text=None)
    r = client.post(
        "/upload",
        data={"course": "lm", "glossary": ""},
        files={"file": ("scan.pdf", pdf_bytes, "application/pdf")},
        headers=_headers(seeded_env["faculty_token"]),
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]
    st = client.get(f"/jobs/{job_id}", headers=_headers(seeded_env["faculty_token"])).json()["status"]
    assert st.startswith("done")
    assert any("Scanned lecture OCR text" in s["text"] for s in store.load_segments())
