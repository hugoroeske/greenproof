"""Trend check – "talk vs. trajectory".

GreenProof's Claim Quality Score asks whether a company *talks* precisely. The trend check asks whether its
absolute emissions actually *move* in the right direction. Our case study showed why both are needed:
a report can be precise (Google, Claim Quality 80.1) while emissions keep rising.

Steps
1. ``find_candidates``: rule-based search for emission table rows (Scope 1, Scope 2 market-based,
   Scope 1+2 market-based, Scope 3) with the year header of the table and the page number.
2. A human checks the candidates (Human Decision Gate, Lecture 04). Checked values are stored in
   ``data/trend_checked.csv`` and always win over the raw rule output.
3. ``trajectory``: absolute change, CAGR and the linear annual reduction rate over the latest three
   reported years, compared with the minimum rates of the SBTi absolute contraction approach
   (4.2 %/yr for 1.5 °C, 2.5 %/yr for well-below 2 °C; SBTi, 2019, p. 23).

Missing data stays "not disclosed" – it is never treated as zero.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

# Minimum linear annual reduction rates, absolute contraction approach (SBTi, 2019, Foundations of
# science-based target setting, v1.0, p. 23): 1.5 °C -> 4.2 %, well-below 2 °C -> 2.5 %.
BENCHMARK = {"scope12": 0.042, "scope3": 0.025}
WINDOW = 3            # latest three reported years = two years of change (same window for every company)
METRIC_LABELS = {
    "scope1": "Scope 1",
    "scope2_mb": "Scope 2 (market-based)",
    "scope12_mb": "Scope 1+2 (market-based)",
    "scope12": "Scope 1+2 (Scope 2 method not stated)",
    "scope2": "Scope 2 (method not stated)",
    "scope3": "Scope 3 (total)",
    "total": "Scope 1+2+3",
    "scope2_lb": "Scope 2 (location-based)",
    "scope12_lb": "Scope 1+2 (location-based)",
}
# Location-based values are a robustness check only: market-based Scope 2 can fall because of purchased
# certificates without any change in the grid electricity used (Bjørn et al., 2022). They never enter the score.
ROBUSTNESS_METRICS = ("scope2_lb", "scope12_lb")
CHECKED_FILE = Path(__file__).resolve().parent.parent / "data" / "trend_checked.csv"

# ----------------------------------------------------------------------------------------- patterns
_S = r"scope\s*"
_PATTERNS = [   # order matters: the most specific label first
    ("scope12_mb", re.compile(_S + r"1\s?(?:and|&|\+|,)\s?(?:" + _S + r")?2\b[^0-9]{0,40}?(?:market|mbm)", re.I)),
    ("scope12", re.compile(_S + r"1\s?(?:and|&|\+|,)\s?(?:" + _S + r")?2\b", re.I)),
    ("scope2_mb", re.compile(_S + r"2\b[^0-9]{0,30}?(?:market|mbm)", re.I)),
    ("scope2", re.compile(_S + r"2\b", re.I)),
    ("scope1", re.compile(_S + r"1\b", re.I)),
    ("scope3", re.compile(_S + r"3\b", re.I)),
]
_SKIP = re.compile(r"categor|upstream|downstream|not included in|by region|by type|intensity|per\s|ratio|"
                   r"location|lbm|region based|%|percent|mwh|kwh|\bgj\b|energy|target|which", re.I)
_YEAR = re.compile(r"(?<![\d,.])(?:FY\s?)?(20[12]\d)(?:\s?/\s?(\d{2}))?(?![\d,])")
_NUM = re.compile(r"(?<![\w.])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d,])|(?<![\w.,])\d+(?:\.\d+)?(?![\d,%])")
_UNITS = [   # (pattern, multiplier to tonnes CO2e) – removed from the line before numbers are read
    (re.compile(r"10,000\s?tonnes?(?:\s?co.?[2₂].?e?)?", re.I), 10_000),
    (re.compile(r"(?:1,000|thousand)\s?(?:metric\s)?(?:tonnes?|tons?)(?:\s?co.?[2₂].?e?)?|\bk\s?t\s?co.?[2₂].?e?\b|\bktco2e?\b", re.I), 1_000),
    (re.compile(r"million\s?(?:metric\s)?(?:tonnes?|tons?)(?:\s?co.?[2₂].?e?)?|\bmtco2e\b", re.I), 1_000_000),
]


@dataclass
class Candidate:
    page: int
    metric: str
    label: str
    years: list[int]
    values: list[float]
    multiplier: int
    line: str


def table_pages(plain_pages: list[str]) -> list[int]:
    """1-based numbers of pages that mention a scope and at least two years – the only pages worth laying out."""
    out = []
    for n, t in enumerate(plain_pages, start=1):
        if re.search(r"scope\s*[123]", t, re.I) and len(set(_YEAR.findall(t))) >= 2:
            out.append(n)
    return out


def layout_pages(pdf_bytes: bytes, only: list[int] | None = None) -> list[str]:
    """Page text that keeps table rows on one line (pdfplumber layout mode). Pages not in `only` stay empty."""
    import pdfplumber
    pages = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for n, p in enumerate(pdf.pages, start=1):
            if only is not None and n not in only:
                pages.append("")
                continue
            try:
                pages.append(p.extract_text(layout=True, x_density=4) or "")
            except Exception:   # damaged page – keep the page number
                pages.append("")
    return pages


def _years(line: str) -> list[int]:
    """'2023 2024 2025' -> [2023, 2024, 2025]; 'FY 2023/24 2024/25' -> [2024, 2025] (fiscal-year end)."""
    out = []
    for y, yy in _YEAR.findall(line):
        out.append(2000 + int(yy) if yy else int(y))
    return out


def _header_years(lines: list[str], i: int, lookback: int = 60) -> list[int]:
    """Distinct years of the nearest table header above line i, in the order of the columns."""
    for j in range(i - 1, max(-1, i - lookback), -1):
        ys = _years(lines[j])
        nums = [float(n.replace(",", "")) for n in _NUM.findall(_YEAR.sub(" ", lines[j]))]
        if len(ys) >= 2 and (len(nums) <= 2 or all(n < 10 for n in nums)):   # a header row: years, few other numbers
            seen = []
            for y in ys:
                if y not in seen:
                    seen.append(y)
            if seen in (sorted(seen), sorted(seen, reverse=True)):
                return seen
    return []


def _multiplier(line: str, page_text: str) -> tuple[str, int]:
    for rx, m in _UNITS:
        if rx.search(line):
            return rx.sub(" ", line), m
    for rx, m in _UNITS:                              # unit stated once for the whole table, e.g. "(unit: 1,000 tonnes)"
        for hit in rx.finditer(page_text):
            before = page_text[max(0, hit.start() - 12): hit.start()].lower()
            if "(" in before or "unit" in before:
                return line, m
    return line, 1


_TOKEN_NUM = re.compile(r"^\(?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\)?[*†‡]*$")


_UNIT_WORD = re.compile(r"\(?(?:k|m)?t?\s?co[2₂]-?e?q?\)?", re.I)     # "tCO2e" between label and numbers
_CELL_UNITS = {"t": 1, "tco2e": 1, "kt": 1_000, "ktco2e": 1_000, "mt": 1_000_000, "mtco2e": 1_000_000}


def _row_values(body: str, k: int) -> list[float] | None:
    """The first k numbers that directly follow the row label (a few unit words in between are allowed)."""
    tokens = body.split()
    i, skipped = 0, 0
    while i < len(tokens) and not _TOKEN_NUM.match(tokens[i]):   # label rest / unit, e.g. "(market-based) tCO2e"
        i += 1
        skipped += 1
        tok = tokens[i - 1]
        if skipped > 4 or (any(ch.isdigit() for ch in tok) and not _UNIT_WORD.fullmatch(tok)):
            return None
    vals, unit = [], None
    while i < len(tokens):
        m = _TOKEN_NUM.match(tokens[i].lstrip("★☆"))
        if m:
            vals.append(float(m.group(1).replace(",", "")))
        elif tokens[i].lower() in _CELL_UNITS:      # "1,433 kt 1,207 kt": unit repeated in every cell
            unit = _CELL_UNITS[tokens[i].lower()]
        else:
            break
        i += 1
    if unit is not None:
        vals = [-v * unit for v in vals]            # negative = already in tonnes (see find_candidates)
    while len(vals) > k and vals[0] < 10:          # a footnote number right after the label
        vals = vals[1:]
    if len(vals) < k:
        return None
    return vals[:k]


def find_candidates(pages: list[str]) -> list[Candidate]:
    """All table rows that look like an emissions time series, with page and year header."""
    found: list[Candidate] = []
    for page_no, text in enumerate(pages, start=1):
        if not text:
            continue
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if not re.search(r"scope\s*[123]", line, re.I):
                continue
            years = _header_years(lines, i)
            if len(years) < 2:
                continue
            # a line can hold two tables side by side: split at every scope label
            starts = sorted({m.start() for _, rx in _PATTERNS for m in rx.finditer(line)})
            for k, st in enumerate(starts):
                seg = line[st: starts[k + 1] if k + 1 < len(starts) else len(line)]
                metric = next((name for name, rx in _PATTERNS if rx.match(seg)), None)
                if metric is None or _SKIP.search(seg[:60]) or _SKIP.search(" ".join(line[max(0, st - 40): st].split())):
                    continue
                seg_clean, mult = _multiplier(seg, text)
                body = seg_clean[re.match(r"scope\s*\d", seg_clean, re.I).end():]
                # also allow "Direct emissions (Scope 1) …": the label may start before the scope words
                vals = _row_values(body, len(years))
                if vals is None:
                    continue
                if vals[0] < 0:                              # unit came with the cells -> no table multiplier
                    vals, mult = [-v for v in vals], 1
                if all(v < 10 for v in vals):
                    continue
                found.append(Candidate(page_no, metric, " ".join(seg.split())[:90], years, vals, mult,
                                       " ".join(line.split())[:200]))
    return found


def candidates_frame(cands: list[Candidate], company: str = "") -> pd.DataFrame:
    """Long format: one row per company, metric, year – the table a human checks."""
    rows = []
    for c in cands:
        for y, v in zip(c.years, c.values):
            rows.append({"company": company, "metric": c.metric, "year": y, "value_tco2e": v * c.multiplier,
                         "page": c.page, "label": c.label, "source": "rules"})
    return pd.DataFrame(rows, columns=["company", "metric", "year", "value_tco2e", "page", "label", "source"])


def best_series(cands: pd.DataFrame) -> pd.DataFrame:
    """Per metric keep one table row (same page + label): most years, newest year, then the largest latest
    value – a company total is larger than its regional or divisional parts."""
    if cands.empty:
        return cands
    keep = []
    for metric, g in cands.groupby("metric"):
        rows = g.groupby(["page", "label"]).agg(count=("year", "count"), last=("year", "max")).reset_index()
        latest = g.sort_values("year").groupby(["page", "label"])["value_tco2e"].last().rename("latest").reset_index()
        rows = rows.merge(latest, on=["page", "label"]).sort_values(["count", "last", "latest"], ascending=False)
        page, label = rows.iloc[0][["page", "label"]]
        keep.append(g[(g["page"] == page) & (g["label"] == label)])
    return pd.concat(keep).drop_duplicates(["metric", "year"]).reset_index(drop=True)


def load_checked(path: Path = CHECKED_FILE) -> pd.DataFrame:
    if not Path(path).exists():
        return pd.DataFrame(columns=["company", "metric", "year", "value_tco2e", "page", "label", "source"])
    df = pd.read_csv(path, comment="#")
    df["source"] = "checked"
    return df


def series_for(company: str, rules: pd.DataFrame, checked: pd.DataFrame | None = None) -> pd.DataFrame:
    """Checked values win; rule values fill only metrics nobody has checked yet."""
    checked = load_checked() if checked is None else checked
    mine = checked[checked["company"].str.lower() == company.lower()] if not checked.empty else checked
    if not mine.empty:
        return mine.reset_index(drop=True)
    return best_series(rules)


# ----------------------------------------------------------------------------------------- metrics
def _metric_series(df: pd.DataFrame, metric: str) -> pd.Series:
    s = df[df["metric"] == metric].groupby("year")["value_tco2e"].first().sort_index()
    return s.dropna()


def scope12_series(df: pd.DataFrame) -> pd.Series:
    """Scope 1+2, market-based where the report says so.

    Order: reported Scope 1+2 market-based -> Scope 1 + Scope 2 market-based -> reported Scope 1+2 with the
    Scope 2 method not stated -> Scope 1 + Scope 2 (method not stated). The series carries the choice in
    ``.attrs["method"]`` so the app and the slides can say which one was used.
    """
    def pair(a: str, b: str) -> pd.Series:
        s1, s2 = _metric_series(df, a), _metric_series(df, b)
        both = s1.index.intersection(s2.index)
        return (s1[both] + s2[both]).sort_index()

    options = [(_metric_series(df, "scope12_mb"), "market-based"), (pair("scope1", "scope2_mb"), "market-based"),
               (_metric_series(df, "scope12"), "Scope 2 method not stated"), (pair("scope1", "scope2"), "Scope 2 method not stated")]
    for series, method in options:
        if len(series) >= 2:
            series.attrs["method"] = method
            return series
    out = pd.Series(dtype=float)
    out.attrs["method"] = "not disclosed"
    return out


def change(series: pd.Series, window: int = WINDOW) -> dict:
    """Absolute change, CAGR and linear annual reduction rate over the latest `window` reported years."""
    s = series.dropna().sort_index().iloc[-window:]
    if len(s) < 2:
        return {"first_year": None, "last_year": None, "first": None, "last": None,
                "change_pct": None, "cagr_pct": None, "reduction_rate_pct": None, "rate": None}
    y0, y1 = int(s.index[0]), int(s.index[-1])
    v0, v1 = float(s.iloc[0]), float(s.iloc[-1])
    years = y1 - y0
    return {"first_year": y0, "last_year": y1, "first": v0, "last": v1,
            "change_pct": round((v1 / v0 - 1) * 100, 1),
            "cagr_pct": round(((v1 / v0) ** (1 / years) - 1) * 100, 1),
            "reduction_rate_pct": round((v0 - v1) / v0 / years * 100, 1),
            "rate": (v0 - v1) / v0 / years}          # unrounded, used for the score


def scope12_lb_series(df: pd.DataFrame) -> pd.Series:
    """Scope 1+2 with location-based Scope 2: reported total, else Scope 1 + Scope 2 (location-based)."""
    reported = _metric_series(df, "scope12_lb")
    if len(reported) >= 2:
        return reported
    s1, s2 = _metric_series(df, "scope1"), _metric_series(df, "scope2_lb")
    both = s1.index.intersection(s2.index)
    return (s1[both] + s2[both]).sort_index()


def scope2_robustness(df: pd.DataFrame, window: int = WINDOW) -> dict:
    """Scope 1+2 change market-based vs. location-based over the same window (percent).

    A large gap means the market-based cut rests on contractual instruments (certificates, PPAs), not on less
    grid electricity – the trend is then read with care. Returns None values when location-based data is missing.
    """
    mb, lb = scope12_series(df), scope12_lb_series(df)
    years = mb.index.intersection(lb.index)
    if len(years) < 2:
        return {"market_based_pct": change(mb, window)["change_pct"], "location_based_pct": None, "gap_pp": None}
    m, l = change(mb[years], window), change(lb[years], window)
    return {"market_based_pct": m["change_pct"], "location_based_pct": l["change_pct"],
            "gap_pp": round(l["change_pct"] - m["change_pct"], 1)}


def _part(rate: float | None, bench: float) -> float | None:
    """Share of the benchmark rate reached, 0–1 (rising emissions = 0, faster than the benchmark = 1)."""
    if rate is None:
        return None
    return max(0.0, min(1.0, rate / bench))


def trajectory(df: pd.DataFrame, window: int = WINDOW) -> dict:
    """Trajectory Score 0–100: half Scope 1+2 (vs. 4.2 %/yr), half Scope 3 (vs. 2.5 %/yr).

    Without Scope 3 data the score uses Scope 1+2 only and is marked as partial.
    """
    s12_series = scope12_series(df)
    s12 = change(s12_series, window)
    s3 = change(_metric_series(df, "scope3"), window)
    p12, p3 = _part(s12["rate"], BENCHMARK["scope12"]), _part(s3["rate"], BENCHMARK["scope3"])
    if p12 is None and p3 is None:
        score, basis = None, "not disclosed"
    elif p3 is None:
        score, basis = round(100 * p12, 1), "Scope 1+2 only (partial)"
    elif p12 is None:
        score, basis = round(100 * p3, 1), "Scope 3 only (partial)"
    else:
        score, basis = round(50 * p12 + 50 * p3, 1), "Scope 1+2 and Scope 3"
    total = None
    t12, t3 = scope12_series(df), _metric_series(df, "scope3")
    both = t12.index.intersection(t3.index)
    if len(both) >= 2:
        total = change((t12[both] + t3[both]).sort_index(), window)
    return {"score": score, "basis": basis, "scope12": s12, "scope3": s3, "total": total,
            "scope2_method": s12_series.attrs.get("method", "not disclosed"), "share12": p12, "share3": p3}


def flag(claim_quality: float | None, traj: dict, cut: float = 50) -> str:
    """'Precise talk, rising emissions' = good claim wording while absolute emissions go up."""
    total = traj.get("total") or {}
    rising = total.get("change_pct")
    if rising is None:
        rising = (traj.get("scope12") or {}).get("change_pct")
    if rising is None:
        return "Trend not disclosed"
    if claim_quality is not None and claim_quality >= cut and rising > 0:
        return "Precise talk, rising emissions"
    if rising > 0:
        return "Rising emissions"
    parts = [traj.get("share12"), traj.get("share3")]
    if all(p is not None and p >= 1 for p in parts):      # both parts at or above the SBTi minimum rate
        return "Falling at benchmark pace"
    return "Falling, but slower than the benchmark"


def _window(t: dict) -> str:
    parts = [p for p in (t["scope12"], t["scope3"], t["total"] or {}) if p.get("first_year")]
    if not parts:
        return "not disclosed"
    return f"{min(p['first_year'] for p in parts)}–{max(p['last_year'] for p in parts)}"


def trend_row(company: str, df: pd.DataFrame, claim_quality: float | None = None) -> dict:
    t = trajectory(df)
    tot = t["total"] or {}
    return {
        "company": company,
        "window": _window(t),
        "scope12_change_%": t["scope12"]["change_pct"],
        "scope3_change_%": t["scope3"]["change_pct"],
        "total_change_%": tot.get("change_pct"),
        "trajectory": t["score"],
        "basis": t["basis"],
        "scope2_method": t["scope2_method"],
        "flag": flag(claim_quality, t),
    }


def rules_from_pdf(pdf_bytes: bytes, company: str = "") -> pd.DataFrame:
    """Rule proposals for one report: every candidate row with page and label (long format)."""
    from .extract import extract_pages
    only = table_pages(extract_pages(pdf_bytes))
    if not only:
        return candidates_frame([], company)
    return candidates_frame(find_candidates(layout_pages(pdf_bytes, only)), company)


def series_table(df: pd.DataFrame) -> pd.DataFrame:
    """Wide table for the app and slides: one row per metric, one column per year, plus page and source.
    Missing values stay empty ("not disclosed"), never zero."""
    if df.empty:
        return pd.DataFrame(columns=["metric", "page", "source"])
    d = df.copy()
    d["metric"] = d["metric"].map(METRIC_LABELS).fillna(d["metric"])
    wide = d.pivot_table(index="metric", columns="year", values="value_tco2e", aggfunc="first")
    wide.columns = [str(int(c)) for c in wide.columns]
    meta = d.groupby("metric").agg(page=("page", lambda p: ", ".join(str(int(x)) for x in sorted(set(p)))),
                                   source=("source", "first"))
    return wide.join(meta).reset_index()


# ----------------------------------------------------------------------------------------- target path & decoupling
TARGETS_FILE = Path(__file__).resolve().parent.parent / "data" / "targets_checked.csv"


def load_targets(path: Path = TARGETS_FILE) -> pd.DataFrame:
    if not Path(path).exists():
        return pd.DataFrame()
    return pd.read_csv(path, comment="#")


def target_gap(t: dict) -> dict:
    """Achieved reduction vs. the linear path from base year to target year (percentage points).

    achieved = (base - latest) / base, from the two checked values; the reported reduction is used only when the
    report prints no base-year value. Positive gap = ahead of the path. Missing data -> "not disclosed".
    """
    def num(k):
        v = t.get(k)
        return None if v is None or pd.isna(v) else float(v)

    pct, y0, y1, yl = num("reduction_pct"), num("base_year"), num("target_year"), num("latest_year")
    base, latest, reported = num("base_value_tco2e"), num("latest_value_tco2e"), num("achieved_pct_reported")
    out = {"achieved_pct": None, "required_pct": None, "gap_pp": None, "status": "not disclosed", "achieved_source": None}
    if None in (pct, y0, y1, yl) or y1 <= y0:
        return out
    if base and latest is not None:
        achieved, src = (base - latest) / base * 100, "computed"
    elif reported is not None:
        achieved, src = reported, "reported"
    else:
        return out
    required = pct * (yl - y0) / (y1 - y0)
    gap = achieved - required
    out.update(achieved_pct=round(achieved, 1), required_pct=round(required, 1), gap_pp=round(gap, 1),
               achieved_source=src,
               status="on path" if abs(gap) < 1 else ("ahead of path" if gap > 0 else "behind path"))
    return out


def decoupling(emissions_change_pct: float | None, revenue_change_pct: float | None) -> str:
    """Absolute decoupling = emissions fall while revenue grows; relative = emissions grow slower than revenue."""
    if emissions_change_pct is None or revenue_change_pct is None:
        return "not disclosed"
    if revenue_change_pct > 0 and emissions_change_pct < 0:
        return "absolute decoupling"
    if emissions_change_pct < revenue_change_pct:
        return "relative decoupling"
    return "no decoupling"
