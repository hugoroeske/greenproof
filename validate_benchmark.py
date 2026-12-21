"""External validation of the claim detector against expert labels – no own labelling needed.

Benchmark: the environmental-claims dataset of Stammbach et al. (2023, ACL), 2,647 sentences from annual reports,
earnings calls and TCFD reports, labelled by four expert annotators (claim / no claim; ties removed).
Licence CC BY-NC-SA 4.0 – the data is downloaded at run time and NOT stored in this repository.

    python validate_benchmark.py            # clones the dataset repo into ~/.cache/greenproof and evaluates
    python validate_benchmark.py --data DIR # use a local copy of the dataset's data/ folder

Writes data/benchmark_results.json (our metrics only, no dataset text).
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from sklearn.metrics import accuracy_score, cohen_kappa_score, precision_recall_fscore_support

from screener.classify import is_environmental_claim
from screener.validation import kappa_label

ROOT = Path(__file__).parent
REPO = "https://github.com/dominiksinsaarland/environmental_claims.git"
CACHE = Path.home() / ".cache" / "greenproof" / "environmental_claims"
OUT = ROOT / "data" / "benchmark_results.json"
# Published results on the same test split (Stammbach et al., 2023, Table 2, p. 1053), F1 in %
PUBLISHED_TEST_F1 = {"Random baseline": 33.5, "TF-IDF SVM": 69.1, "ClimateBERT (fine-tuned)": 83.8}


def load(data_dir: Path, split: str) -> list[dict]:
    return [json.loads(line) for line in (data_dir / f"{split}.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]


def scores(rows: list[dict]) -> dict:
    """Detection metrics of the GreenProof rules against the expert label (1 = environmental claim)."""
    y = [int(r["label"]) for r in rows]
    p = [int(is_environmental_claim(r["text"])) for r in rows]
    prec, rec, f1, _ = precision_recall_fscore_support(y, p, average="binary", zero_division=0)
    kappa = cohen_kappa_score(y, p)
    return {"n": len(y), "claims": sum(y), "accuracy_pct": round(100 * accuracy_score(y, p), 1),
            "precision_pct": round(100 * prec, 1), "recall_pct": round(100 * rec, 1), "f1_pct": round(100 * f1, 1),
            "kappa": round(kappa, 2), "kappa_band": kappa_label(kappa)}


def ensure_data(data_dir: Path | None) -> Path:
    if data_dir:
        return data_dir
    if not (CACHE / "data" / "test.jsonl").exists():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--depth", "1", REPO, str(CACHE)], check=True)
    return CACHE / "data"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=None)
    data_dir = ensure_data(ap.parse_args().data)
    test = load(data_dir, "test")
    full = test + load(data_dir, "dev") + load(data_dir, "train")
    result = {"source": "Stammbach et al. (2023), environmental claims dataset (CC BY-NC-SA 4.0)",
              "test": scores(test), "all": scores(full), "published_test_f1_pct": PUBLISHED_TEST_F1,
              "annotator_agreement": "Krippendorff's alpha 0.47 between the four expert annotators (Stammbach et al., 2023, p. 1052)"}
    OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
