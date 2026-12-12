"""RQ1: Word error rate on one lecture clip, with and without a glossary.
Usage: python eval/wer_compare.py eval/ref.txt 152 203
  ref.txt = what you typed by listening. 152 and 203 = clip start and end in seconds."""
import sys, glob
sys.path.insert(0, ".")
import jiwer
from app.transcribe import _get_model
from app.config import UPLOAD_DIR

GLOSSARY = ("LLM, RLHF, GPT-3, GPT-4, PaLM 2, Llama, reinforcement learning with human feedback, "
            "stochastic, neural network, ChatGPT, OpenAI")

ref_path, start, end = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
files = sorted(glob.glob(str(UPLOAD_DIR / "*.mp4")))
video = sys.argv[4] if len(sys.argv) > 4 else files[-1]
print("Video:", video)

norm = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(),
                      jiwer.RemoveMultipleSpaces(), jiwer.Strip()])
reference = norm(open(ref_path, encoding="utf-8").read())
model = _get_model()

def transcribe_clip(prompt):
    kw = dict(vad_filter=True, initial_prompt=prompt, language="en")
    try:
        segs, _ = model.transcribe(video, clip_timestamps=[max(0, start - 3), end + 3], **kw)
    except TypeError:                      # older faster-whisper: transcribe everything
        segs, _ = model.transcribe(video, **kw)
    return " ".join(s.text.strip() for s in segs if start <= (s.start + s.end) / 2 <= end)

report = []
for label, prompt in (("Without glossary", None), ("With glossary", GLOSSARY)):
    print(f"\nTranscribing: {label} ...")
    hyp = norm(transcribe_clip(prompt))
    out = jiwer.process_words(reference, hyp)
    n = len(reference.split())
    line = (f"{label}: WER {out.wer:.1%}  (substitutions {out.substitutions}, "
            f"deletions {out.deletions}, insertions {out.insertions}, reference words {n})")
    print(line); report.append(line)
    try:
        print(jiwer.visualize_alignment(out, show_measures=False))
    except Exception:
        print("Whisper wrote:", hyp)
open("eval/results_wer.txt", "w", encoding="utf-8").write("\n".join(report))
print("\nSaved to eval/results_wer.txt")
