"""Text extraction from PDF and PPTX: one segment per page / slide."""
def extract_pdf(path):
    import fitz
    segs = []
    for i, page in enumerate(fitz.open(str(path)), 1):
        t = page.get_text().strip()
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
