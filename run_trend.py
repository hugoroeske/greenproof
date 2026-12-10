"""Final-project run: Claim Quality + Evidence (from results/final) + Trend check for every report in reports/.

    python run_trend.py            # needs results/final/claims.csv and meta.json (rule-mode screening)

Writes results/final/final_table.csv   one row per company: talk, evidence, trajectory, flag
       results/final/trend_values.csv  the emission values used (checked or rules), with page
       results/final/rules_vs_checked.csv  how often the rules alone found the checked value
       results/final/target_gaps.csv   achieved reduction vs. the linear path to each company's own target
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from screener import trend
from screener.naming import company_from_filename

ROOT = Path(__file__).parent
OUT = ROOT / "results" / "final"


def rule_hits(rules: pd.DataFrame, checked: pd.DataFrame) -> pd.DataFrame:
    """For every checked value: did the rules (best row per metric) give the same number (±0.5 %)?"""
    best = trend.best_series(rules)
    rows = []
    for r in checked[~checked["metric"].isin(trend.ROBUSTNESS_METRICS)].itertuples():   # rules skip location-based rows
        same = best[(best["metric"] == r.metric) & (best["year"] == r.year)] if not best.empty else best
        val = float(same["value_tco2e"].iloc[0]) if len(same) else None
        rows.append({"company": r.company, "metric": r.metric, "year": r.year, "checked": r.value_tco2e,
                     "rules": val, "page_checked": r.page, "page_rules": int(same["page"].iloc[0]) if len(same) else None,
                     "match": val is not None and abs(val - r.value_tco2e) <= 0.005 * r.value_tco2e})
    return pd.DataFrame(rows)


def main() -> None:
    claims = pd.read_csv(OUT / "claims.csv")
    meta = json.loads((OUT / "meta.json").read_text())
    quality = claims[claims["points"].notna()].groupby("company")["points"].mean().round(1)
    rated = claims[claims["points"].notna()].groupby("company").size()
    checked = trend.load_checked()

    table, values, hits = [], [], []
    for pdf in sorted((ROOT / "reports").glob("*.pdf")):
        company = company_from_filename(pdf.name)
        rules = trend.rules_from_pdf(pdf.read_bytes(), company)
        used = trend.series_for(company, rules, checked)
        values.append(used.assign(company=company))
        hits.append(rule_hits(rules, checked[checked["company"] == company]))
        q = float(quality[company]) if company in quality else None
        row = trend.trend_row(company, used, q)
        rob = trend.scope2_robustness(used)
        row.update({"scope12_mb_change_%": rob["market_based_pct"], "scope12_lb_change_%": rob["location_based_pct"]})
        table.append({"company": company, "claim_quality": q, "rated_claims": int(rated.get(company, 0)),
                      "evidence": meta[company]["evidence"], **{k: v for k, v in row.items() if k != "company"}})
        print(company, row["flag"], flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(table).to_csv(OUT / "final_table.csv", index=False)
    targets = trend.load_targets()
    pd.DataFrame([{**r, **trend.target_gap(r)} for r in targets.to_dict("records")]).to_csv(OUT / "target_gaps.csv", index=False)
    pd.concat(values).to_csv(OUT / "trend_values.csv", index=False)
    h = pd.concat(hits)
    h.to_csv(OUT / "rules_vs_checked.csv", index=False)
    print(f"rules matched {int(h['match'].sum())} of {len(h)} checked values")


if __name__ == "__main__":
    main()
