"""Trend check ("talk vs. trajectory"): parsing, units, human-checked override, metrics and flag."""
from pathlib import Path

import pandas as pd
import pytest

from screener import trend

ROOT = Path(__file__).resolve().parents[1]


def frame(rows):
    return pd.DataFrame(rows, columns=["company", "metric", "year", "value_tco2e", "page", "label", "source"])


def series(metric, values, start=2023, page=10):
    return [("X", metric, start + i, v, page, metric, "checked") for i, v in enumerate(values)]


# ------------------------------------------------------------------ parsing
def test_years_handles_fiscal_years():
    assert trend._years("2023 2024 2025") == [2023, 2024, 2025]
    assert trend._years("FY 2023/24   FY 2024/25") == [2024, 2025]


def test_header_years_keeps_column_order_and_skips_text_lines():
    lines = ["Our target for 2030 versus 2019 is ambitious, 42 % and 55 % and 70 %.",   # prose: too many numbers
             "Indicator        2025      2024      2023",
             "Scope 1          10        11        12"]
    assert trend._header_years(lines, 2) == [2025, 2024, 2023]


def test_row_values_reads_first_numbers_after_label_and_unit():
    assert trend._row_values(" emissions tCO2e 31,500 18,400 305-1 12", 2) == [31500, 18400]
    assert trend._row_values(" (market-based) 1,433 kt 1,207 kt", 2) == [-1_433_000, -1_207_000]   # cell unit -> tonnes
    assert trend._row_values(" emissions 12,000", 2) is None                                       # too few values


def test_find_candidates_table_with_units_and_skip_rules():
    page = "\n".join([
        "GHG emissions (unit: 1,000 tonnes CO2e)     2023      2024     2025",
        "Scope 1                                     3,733     4,725    4,646",
        "Scope 2 (market-based)                      9,558    10,164    9,511",
        "Scope 2 (location-based)                    9,900    10,500    9,800",
        "Scope 3 category 1                          50,000   51,000   52,000",
        "Scope 3                                    107,035  100,703  103,388",
    ])
    rows = trend.candidates_frame(trend.find_candidates([page]), "Samsung")
    got = {(r.metric, r.year): r.value_tco2e for r in rows.itertuples()}
    assert got[("scope1", 2025)] == 4_646_000
    assert got[("scope2_mb", 2023)] == 9_558_000
    assert got[("scope3", 2024)] == 100_703_000
    assert set(rows["metric"]) == {"scope1", "scope2_mb", "scope3"}          # location-based and categories skipped
    assert set(rows["page"]) == {1}


def test_demo_report_table_is_found_with_page():
    pdf = (ROOT / "demo" / "Vireo_Footwear_2025.pdf").read_bytes()
    rules = trend.rules_from_pdf(pdf, "Vireo Footwear")
    s12 = trend.scope12_series(trend.best_series(rules))
    assert dict(s12) == {2019: 31_500 + 45_100, 2025: 18_400 + 22_800}
    assert set(rules["page"]) == {1}


# ------------------------------------------------------------------ checked values (Human Decision Gate)
def test_checked_values_win_over_rules():
    rules = frame(series("scope1", [100, 90, 80]))
    rules["source"] = "rules"
    checked = frame(series("scope1", [100, 95, 85]))
    checked["company"] = "x"                                                  # case-insensitive company match
    out = trend.series_for("X", rules, checked)
    assert list(out["value_tco2e"]) == [100, 95, 85]
    assert set(out["source"]) == {"checked"}
    assert list(trend.series_for("Other", rules, checked)["value_tco2e"]) == [100, 90, 80]


def test_checked_file_covers_nine_companies_with_pages():
    checked = trend.load_checked()
    assert checked["company"].nunique() == 9
    assert checked["page"].notna().all() and (checked["value_tco2e"] > 0).all()
    assert not checked.duplicated(["company", "metric", "year"]).any()


# ------------------------------------------------------------------ metrics
def test_change_cagr_and_linear_rate():
    c = trend.change(pd.Series({2023: 100.0, 2024: 95.0, 2025: 81.0}))
    assert c["change_pct"] == -19.0
    assert c["reduction_rate_pct"] == 9.5                                     # 19 % over 2 years, linear
    assert c["cagr_pct"] == -10.0
    assert trend.change(pd.Series({2025: 5.0}))["change_pct"] is None          # one year = no trend


def test_window_uses_latest_three_years():
    c = trend.change(pd.Series({2020: 1.0, 2021: 50.0, 2022: 100.0, 2023: 80.0}))
    assert (c["first_year"], c["last_year"]) == (2021, 2023)


def test_scope12_prefers_market_based_and_reports_method():
    df = frame(series("scope1", [10, 10]) + series("scope2_mb", [20, 10]) + series("scope2", [99, 99]))
    s = trend.scope12_series(df)
    assert list(s) == [30, 20] and s.attrs["method"] == "market-based"
    df = frame(series("scope1", [10, 10]) + series("scope2", [20, 10]))
    assert trend.scope12_series(df).attrs["method"] == "Scope 2 method not stated"


def test_trajectory_score_against_sbti_rates():
    # Scope 1+2 falls 4.2 %/yr (full half), Scope 3 falls 1.25 %/yr (half of 2.5 % -> quarter)
    df = frame(series("scope12_mb", [1000, 958, 916]) + series("scope3", [10000, 9875, 9750]))
    t = trend.trajectory(df)
    assert t["score"] == 75.0 and t["basis"] == "Scope 1+2 and Scope 3"


def test_missing_data_is_not_disclosed_never_zero():
    t = trend.trajectory(frame(series("scope3", [100])))
    assert t["score"] is None and t["basis"] == "not disclosed"
    row = trend.trend_row("X", frame([]), claim_quality=80)
    assert row["flag"] == "Trend not disclosed" and row["window"] == "not disclosed"
    assert row["scope12_change_%"] is None
    partial = trend.trajectory(frame(series("scope12_mb", [100, 90])))
    assert partial["basis"] == "Scope 1+2 only (partial)"


@pytest.mark.parametrize("quality, s3, expected", [
    (80.1, [100, 120, 140], "Precise talk, rising emissions"),
    (40.0, [100, 120, 140], "Rising emissions"),
    (80.1, [100, 90, 80], "Falling at benchmark pace"),
    (80.1, [100, 99.5, 99], "Falling, but slower than the benchmark"),
])
def test_flag(quality, s3, expected):
    df = frame(series("scope12_mb", [10, 9, 8]) + series("scope3", [x * 100 for x in s3]))
    assert trend.trend_row("X", df, quality)["flag"] == expected


def test_series_table_keeps_gaps_empty():
    df = frame(series("scope1", [10, 9, 8]) + [("X", "scope3", 2025, 50, 11, "Scope 3", "checked")])
    wide = trend.series_table(df).set_index("metric")
    assert pd.isna(wide.loc["Scope 3 (total)", "2023"])
    assert wide.loc["Scope 3 (total)", "page"] == "11"


# ------------------------------------------------------------------ target path and decoupling
def test_target_gap_from_values_and_linear_path():
    g = trend.target_gap({"reduction_pct": 50, "base_year": 2019, "target_year": 2030, "latest_year": 2025,
                          "base_value_tco2e": 8_002_500, "latest_value_tco2e": 14_473_100})
    assert g["required_pct"] == 27.3 and g["achieved_pct"] == -80.9
    assert g["status"] == "behind path" and g["achieved_source"] == "computed"


def test_target_gap_uses_reported_value_only_without_base():
    g = trend.target_gap({"reduction_pct": 50, "base_year": 2019, "target_year": 2030, "latest_year": 2024,
                          "achieved_pct_reported": 39.6})
    assert g["achieved_source"] == "reported" and g["status"] == "ahead of path"
    none = trend.target_gap({"reduction_pct": 50, "base_year": 2019, "target_year": 2030, "latest_year": 2026})
    assert none["status"] == "not disclosed" and none["gap_pp"] is None


def test_targets_file_has_pages_for_nine_companies():
    t = trend.load_targets()
    assert t["company"].nunique() == 9 and t["page_target"].notna().all()


@pytest.mark.parametrize("em, rev, expected", [(-5, 10, "absolute decoupling"), (26.3, 31.0, "relative decoupling"),
                                               (32.7, 31.0, "no decoupling"), (None, 31.0, "not disclosed")])
def test_decoupling(em, rev, expected):
    assert trend.decoupling(em, rev) == expected


# ------------------------------------------------------------------ Scope 2 robustness (location-based)
def test_location_based_is_robustness_only():
    mb = series("scope1", [10, 10, 10]) + series("scope2_mb", [90, 60, 40])
    lb = series("scope2_lb", [90, 95, 100])
    df = frame(mb + lb)
    r = trend.scope2_robustness(df)
    assert r["market_based_pct"] == -50.0 and r["location_based_pct"] == 10.0 and r["gap_pp"] == 60.0
    assert trend.trajectory(df)["score"] == trend.trajectory(frame(mb))["score"]       # never enters the score


def test_robustness_without_location_data_is_not_disclosed():
    r = trend.scope2_robustness(frame(series("scope12_mb", [100, 90, 80])))
    assert r["location_based_pct"] is None and r["gap_pp"] is None


def test_checked_google_location_based_rises_while_market_based_falls():
    ch = trend.load_checked()
    r = trend.scope2_robustness(ch[ch["company"] == "Google"])
    assert r["market_based_pct"] < 0 < r["location_based_pct"]
