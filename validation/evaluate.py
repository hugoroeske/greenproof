"""Evaluate the GreenProof hand validation.

Usage:
    python evaluate.py labeling.xlsx

Reads the 'labeling' tab (one column per rater) and the hidden 'tool_answers' tab and prints:
  - accuracy and Cohen's kappa of the tool vs. the majority human label (9 categories and 4 traffic lights)
  - Cohen's kappa for every pair of raters
  - Fleiss' kappa across all raters
  - a confusion matrix (rows = majority human label, columns = tool)
Requires pandas, openpyxl (to read .xlsx) and scikit-learn.
"""
from __future__ import annotations

import sys
from itertools import combinations

import pandas as pd
from sklearn.metrics import accuracy_score, cohen_kappa_score

RATERS = ["Kjell", "Hugo", "Axel", "Yanis", "Eva"]
LIGHT = {"OFFSET_NEUTRALITY": "red", "GENERIC": "red", "OVERSTATED": "yellow", "NEUTRALITY_UNSUPPORTED": "yellow",
         "FUTURE_NO_PLAN": "yellow", "FUTURE_WITH_PLAN": "green", "SPECIFIC": "green", "VAGUE": "yellow", "OTHER": "grey"}


def landis_koch(k: float) -> str:
    """Interpretation bands from Landis & Koch (1977)."""
    if pd.isna(k):
        return "n/a"
    for limit, label in [(0, "poor"), (0.20, "slight"), (0.40, "fair"), (0.60, "moderate"), (0.80, "substantial")]:
        if k <= limit:
            return label
    return "almost perfect"


def majority(row: pd.Series) -> str | None:
    """Most frequent label; None if there is a tie for first place."""
    counts = row.dropna().value_counts()
    if counts.empty or (len(counts) > 1 and counts.iloc[0] == counts.iloc[1]):
        return None
    return counts.index[0]


def fleiss_kappa(labels: pd.DataFrame) -> float:
    """Fleiss' kappa for items rated by the same number of raters (rows = items, columns = raters)."""
    n = labels.shape[1]
    counts = labels.apply(lambda r: r.value_counts(), axis=1).fillna(0)
    p_cat = counts.sum() / (len(labels) * n)
    p_item = ((counts ** 2).sum(axis=1) - n) / (n * (n - 1))
    p_bar, p_e = p_item.mean(), (p_cat ** 2).sum()
    return float((p_bar - p_e) / (1 - p_e)) if p_e < 1 else float("nan")


def main(path: str) -> None:
    lab = pd.read_excel(path, sheet_name="labeling")
    tool = pd.read_excel(path, sheet_name="tool_answers")
    raters = [r for r in RATERS if r in lab and lab[r].notna().any()]
    for r in raters:
        lab[r] = lab[r].astype("string").str.strip().str.upper().replace({"": pd.NA})
    unknown = set(pd.unique(lab[raters].stack())) - set(LIGHT)
    if unknown:
        sys.exit(f"Unknown labels in the sheet: {sorted(unknown)} – use the dropdown categories.")
    df = lab.merge(tool[["claim_id", "tool_category"]], on="claim_id")
    df["majority"] = df[raters].apply(majority, axis=1)
    rated = df[df["majority"].notna()]

    print(f"Raters with labels: {', '.join(raters)}  |  claims: {len(df)}  |  with a clear majority: {len(rated)}")
    print("\n== Tool vs. majority human label")
    for name, conv in [("9 categories", lambda s: s), ("4 traffic lights", lambda s: s.map(LIGHT))]:
        y_true, y_pred = conv(rated["majority"]), conv(rated["tool_category"])
        k = cohen_kappa_score(y_true, y_pred)
        print(f"  {name:16s} accuracy {accuracy_score(y_true, y_pred):.0%}   Cohen's kappa {k:.2f} ({landis_koch(k)})")

    print("\n== Agreement between raters (Cohen's kappa, 9 categories)")
    for a, b in combinations(raters, 2):
        both = df[[a, b]].dropna()
        if len(both):
            k = cohen_kappa_score(both[a], both[b])
            print(f"  {a:6s} – {b:6s} {k:5.2f} ({landis_koch(k)}, n={len(both)})")
    complete = df[raters].dropna()
    if len(raters) >= 2 and len(complete):
        fk = fleiss_kappa(complete)
        print(f"\n== Fleiss' kappa, all {len(raters)} raters: {fk:.2f} ({landis_koch(fk)}, n={len(complete)} claims)")

    print("\n== Confusion matrix (rows = majority human label, columns = tool)")
    print(pd.crosstab(rated["majority"], rated["tool_category"], margins=True).to_string())
    out = path.rsplit(".", 1)[0] + "_results.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")
    print(f"\nPer-claim results saved to {out}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python evaluate.py labeling.xlsx")
    main(sys.argv[1])
