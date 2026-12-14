# Answer Evaluation Results (PRACTICE run)

- **Dataset**: in-course n=12, out-of-course n=8, course `lm`, `k=3`, `mode=hybrid`, `REFUSE_THRESHOLD=0.55`.
- **Writer model**: `openai/gpt-oss-20b` | **Judge model**: `openai/gpt-oss-20b` (same model: `True`).
- **Run stats**: calls_made=60, cache_hits=18, rate_limits_429=0.
- Lecture faithfulness excludes failed rows and never includes `beyond_text`.

| Mode | Successful rows | Failed | In-course answered | Out-of-course refused | Sentences judged | Uncited | Lecture faithfulness | Removed | `has_extra` (in / out) | Avg ms | Tokens |
| --- | --- | ---: | --- | --- | ---: | ---: | --- | ---: | --- | ---: | ---: |
| `extractive` | 20/20 | 0 | 11/12 | 4/8 | 56 | 31 | 41/56 (73.2%) | 0 | 0/12 / 0/8 | 1018 | 0 |
| `groq_unverified` | 20/20 | 0 | 11/12 | 8/8 | 20 | 9 | 12/20 (60.0%) | 0 | 7/12 / 4/8 | 13757 | 14246 |
| `groq_verified` | 20/20 | 0 | 11/12 | 8/8 | 12 | 9 | 12/12 (100.0%) | 8 | 7/12 / 4/8 | 3911 | 23097 |

- CSV saved to `eval/answers_practice.csv`.
