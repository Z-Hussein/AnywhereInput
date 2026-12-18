"""Print the per-file coverage table from the JSON coverage report.

Usage: python -m pytest tests/ -q --cov=anywhereinput --cov-report=json:cov.json
       python cov_report.py [limit]
"""

import json
import sys
from pathlib import Path

LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 18
ROOT = Path(__file__).resolve().parent
report = ROOT / "cov.json"
if not report.exists():
    print("cov.json not found - run pytest with --cov-report=json:cov.json first")
    raise SystemExit(1)

data = json.loads(report.read_text(encoding="utf-8"))
files = sorted(
    data["files"].items(), key=lambda kv: kv[1]["summary"]["percent_covered"]
)
print(f"{'file':<58}{'cover':>7}{'missing':>9}")
for name, info in files[:LIMIT]:
    short = name.split("anywhereinput")[-1].lstrip("\\/")
    summary = info["summary"]
    print(
        f"{short:<58}{summary['percent_covered']:>6.0f}%{summary['missing_lines']:>9}"
    )
print("TOTAL", round(data["totals"]["percent_covered"], 1), "%")
