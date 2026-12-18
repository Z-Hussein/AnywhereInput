"""Capture-pipeline micro-benchmark.

Measures the stages that dominate a screen frame: mss grab (when a display is
available), BGRA -> PIL conversion, scaling and JPEG encoding.

Run from the repo root:

    python benchmarks/bench_capture.py

Results on the sandbox/dev machine are published in docs/PERFORMANCE.md.
"""

import io
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    print("Pillow is required to run this benchmark.")
    raise SystemExit(1)

WIDTH, HEIGHT = 1920, 1080
SAMPLES = 30


def _timeit(fn, samples: int = SAMPLES) -> float:
    """Return the mean runtime of *fn* in milliseconds."""
    # Warm-up
    fn()
    durations = []
    for _ in range(samples):
        start = time.perf_counter()
        fn()
        durations.append((time.perf_counter() - start) * 1000)
    return statistics.mean(durations)


def _median(fn, samples: int = SAMPLES) -> float:
    fn()
    durations = []
    for _ in range(samples):
        start = time.perf_counter()
        fn()
        durations.append((time.perf_counter() - start) * 1000)
    return statistics.median(durations)


def _synthetic_bgra(width: int, height: int) -> bytes:
    """A non-uniform BGRA frame (gradient + noise-free pattern)."""
    row = bytearray()
    for x in range(width):
        row += bytes(((x * 7) % 256, (x * 3) % 256, (x * 11) % 256, 255))
    row = bytes(row)
    return row * height


def _grab_frame():
    """Real mss grab if a display is available, else None."""
    try:
        import mss

        sct = mss.mss()
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        return sct, sct.grab(monitor), monitor
    except Exception as e:  # headless machine
        print(f"  (real screen grab unavailable: {e})")
        return None, None, None


def main() -> None:
    print(f"Capture pipeline benchmark - {WIDTH}x{HEIGHT}, {SAMPLES} samples\n")

    bgra = _synthetic_bgra(WIDTH, HEIGHT)
    size = (WIDTH, HEIGHT)

    sct, grabbed, monitor = _grab_frame()
    grab_ms = None
    if grabbed is not None:
        bgra = grabbed.bgra
        size = grabbed.size
        grab_ms = _timeit(lambda: sct.grab(monitor))
        print(f"Using a real {size[0]}x{size[1]} grab from monitor {monitor}")
    else:
        print(f"Using a synthetic {WIDTH}x{HEIGHT} frame (headless)\n")

    # 1. BGRA -> PIL RGB
    convert_ms = _timeit(lambda: Image.frombytes("RGB", size, bgra, "raw", "BGRX"))

    img = Image.frombytes("RGB", size, bgra, "raw", "BGRX")

    # 2. Scaling
    scaled_size = (int(size[0] * 0.7), int(size[1] * 0.7))
    resize_ms = _timeit(lambda: img.resize(scaled_size, Image.Resampling.NEAREST))

    # 3. JPEG encoding at several qualities
    encode = {}
    for quality in (40, 70, 95):
        buffer = io.BytesIO()
        encode[quality] = _median(
            lambda q=quality, b=buffer: (
                b.seek(0),
                b.truncate(),
                img.save(b, format="JPEG", quality=q, subsampling=1, optimize=False),
            )
        )

    # 4. Full pipeline as used by the server (convert + resize + encode q40)
    def full_pipeline():
        frame = Image.frombytes("RGB", size, bgra, "raw", "BGRX")
        frame = frame.resize(scaled_size, Image.Resampling.NEAREST)
        buffer = io.BytesIO()
        frame.save(buffer, format="JPEG", quality=40, subsampling=1, optimize=False)

    pipeline_ms = _timeit(full_pipeline)

    print(f"{'stage':<32}{'mean (ms)':>12}")
    print("-" * 44)
    if grab_ms is not None:
        print(f"{'mss screen grab':<32}{grab_ms:>12.2f}")
    print(f"{'BGRA -> PIL RGB':<32}{convert_ms:>12.2f}")
    print(f"{'resize 0.7x (NEAREST)':<32}{resize_ms:>12.2f}")
    for quality, ms in encode.items():
        print(f"{'JPEG encode q' + str(quality):<32}{ms:>12.2f}")
    print("-" * 44)
    print(f"{'full pipeline (q40, 0.7x)':<32}{pipeline_ms:>12.2f}")
    if grab_ms is not None:
        total = grab_ms + pipeline_ms
        print(f"{'grab + full pipeline':<32}{total:>12.2f}")
        print(f"\nTheoretical max FPS: {1000 / total:.0f}")
        sct.close()
    else:
        print(f"\nTheoretical max FPS: {1000 / pipeline_ms:.0f}")


if __name__ == "__main__":
    main()
