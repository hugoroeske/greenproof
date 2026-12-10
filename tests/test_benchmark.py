"""External benchmark: metric calculation and the stored result file."""
import json
from pathlib import Path

import validate_benchmark as vb

ROOT = Path(__file__).resolve().parents[1]


def test_scores_on_tiny_sample():
    rows = [{"text": "Our factories are carbon neutral thanks to offsets.", "label": 1},
            {"text": "Revenue grew by 5 percent in the fourth quarter.", "label": 0}]
    s = vb.scores(rows)
    assert s["n"] == 2 and s["claims"] == 1
    assert 0 <= s["f1_pct"] <= 100 and -1 <= s["kappa"] <= 1


def test_stored_benchmark_results_are_complete():
    r = json.loads((ROOT / "data" / "benchmark_results.json").read_text(encoding="utf-8"))
    assert r["test"]["n"] == 265 and r["all"]["n"] == 2647
    assert r["published_test_f1_pct"]["ClimateBERT (fine-tuned)"] == 83.8
    assert r["test"]["kappa_band"] in {"slight", "fair", "moderate", "substantial", "almost perfect", "poor"}
