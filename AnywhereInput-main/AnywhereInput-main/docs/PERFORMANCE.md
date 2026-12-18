# Performance Notes

Measured with `benchmarks/bench_capture.py`:

```bash
python benchmarks/bench_capture.py
```

## 1920x1080 capture pipeline

Numbers from a Windows virtual display session (2026-12-09, Python 3.12,
30 samples, Pillow 13):

| Stage | Mean time |
|-------|-----------|
| mss screen grab | 33.0 ms |
| BGRA → PIL RGB | 3.6 ms |
| resize 0.7x (NEAREST) | 1.6 ms |
| JPEG encode q40 | 4.0 ms |
| JPEG encode q70 | 4.3 ms |
| JPEG encode q95 | 6.3 ms |
| **Full pipeline (q40, 0.7x)** | **7.6 ms** |
| **grab + full pipeline** | **40.6 ms** |

## Takeaways

1. **The screen grab dominates** in a virtual/remote display session
   (33 ms → ~25 FPS ceiling). On bare-metal hardware the grab is usually
   single-digit milliseconds; the encoding stages are the reliable floor.
2. **JPEG quality is cheap to change**: q40 → q95 costs ~2.3 ms. Lowering
   quality on a congested link barely helps CPU, but it substantially
   reduces bytes on the wire - which is why the adaptive controller lowers
   quality before dropping frames.
3. The pipeline peaks around **130 FPS** without the grab, so the default
   120 FPS target is achievable on fast displays but the grab is the first
   thing to tune (e.g. lower `--scale`, smaller monitor).

## Running on your machine

The benchmark uses a real mss grab when a display is available and falls back
to a synthetic frame otherwise, so it runs anywhere:

```bash
python benchmarks/bench_capture.py
```
