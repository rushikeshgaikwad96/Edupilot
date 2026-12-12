"""Usage: python eval/wer.py reference.txt hypothesis.txt  (RQ1)"""
import sys, jiwer
norm = jiwer.Compose([jiwer.ToLowerCase(), jiwer.RemovePunctuation(),
                      jiwer.RemoveMultipleSpaces(), jiwer.Strip()])
ref, hyp = (open(p).read() for p in sys.argv[1:3])
print(f"WER: {jiwer.wer(norm(ref), norm(hyp)):.3f}")
