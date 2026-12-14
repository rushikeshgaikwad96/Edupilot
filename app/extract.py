"""Text extraction from PDF (with optional Tesseract OCR fallback) and PPTX."""
import shutil
import subprocess


def _ocr_page(page):
    """Run tesseract CLI on a rendered PDF page if tesseract is installed."""
    exe = shutil.which("tesseract")
    if not exe:
        return ""
    png = page.get_pixmap(dpi=200).tobytes("png")
    res = subprocess.run([exe, "stdin", "stdout", "--psm", "6"], input=png, capture_output=True, timeout=30)
    return res.stdout.decode("utf-8", errors="ignore").strip() if res.returncode == 0 else ""


def extract_pdf(path):
    import fitz
    segs = []
    for i, page in enumerate(fitz.open(str(path)), 1):
        t = page.get_text().strip()
        if not t:
            t = _ocr_page(page)
        if t:
            segs.append({"page": i, "text": t})
    return segs

def extract_pptx(path):
    from pptx import Presentation
    segs = []
    for i, slide in enumerate(Presentation(str(path)).slides, 1):
        parts = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame]
        t = "\n".join(p for p in parts if p.strip()).strip()
        if t:
            segs.append({"slide": i, "text": t})
    return segs
