"""Index revenue and profit growth, built from the index's constituents
(src/index_constituents.py) and their Trendlyne figures.

Growth is total-on-total: the sum of constituents' latest quarterly revenue
(or profit) against the sum of the same companies' year-ago figures. An
average of per-company growth percentages is not used, because a handful of
tiny year-ago bases (+12,000% and the like) swamp it.

The export has no year-ago rupee columns, so they are worked back from
Trendlyne's growth figure, which is measured against the *size* of last
year's number: (now - then) / |then|. Where both a profit and a loss last
year would fit, profit is assumed (checked against screener.in for the large
cases).

Companies with a likely one-off are left out of profit growth and listed, so
they can be checked. The test: the gap between net margin and operating
margin moved by more than config.ONE_OFF_MARGIN_POINTS year on year, with the
gap ordinary in one of the two quarters -- profit changed for reasons outside
operations, and not every year.

Returns None where there's no constituent list (SENSEX) or no Trendlyne data.
"""
import pandas as pd

import config
from src import index_constituents, trendlyne_import

# Operating margin isn't comparable for lenders, so it's left out for them.
_NO_OPM_SECTOR = "Banking and Finance"


def year_ago(now: float, growth_pct: float):
    if pd.isna(now) or pd.isna(growth_pct):
        return None
    g = growth_pct / 100
    if 1 + g and now / (1 + g) > 0:
        return now / (1 + g)
    if 1 - g and now / (1 - g) < 0:
        return now / (1 - g)
    return None


def add_year_ago(universe: pd.DataFrame) -> pd.DataFrame:
    """Adds year-ago revenue and profit, and the one_off flag."""
    u = universe.copy()
    for col in ("opm_qtr", "opm_qtr_year_ago"):
        u[col] = pd.to_numeric(u.get(col), errors="coerce")
    u["revenue_then"] = [year_ago(n, g) for n, g in zip(u["revenue_qtr"], u["revenue_yoy_growth"])]
    u["profit_then"] = [year_ago(n, g) for n, g in zip(u["net_profit_qtr"], u["net_profit_yoy_growth"])]
    u["revenue_then"] = pd.to_numeric(u["revenue_then"], errors="coerce")
    u["profit_then"] = pd.to_numeric(u["profit_then"], errors="coerce")
    gap_now = u["net_profit_qtr"] / u["revenue_qtr"] * 100 - u["opm_qtr"]
    gap_then = u["profit_then"] / u["revenue_then"] * 100 - u["opm_qtr_year_ago"]
    limit = config.ONE_OFF_MARGIN_POINTS
    # One of the two quarters must look ordinary: a gap that is large in both
    # is recurring non-operating income (holding companies, developers).
    u["one_off"] = ((gap_now - gap_then).abs() > limit) & (
        (gap_now.abs() <= limit) | (gap_then.abs() <= limit)
    )
    return u


def _growth(rows: pd.DataFrame, now: str, then: str):
    rows = rows.dropna(subset=[now, then])
    base = rows[then].sum()
    return (rows[now].sum() / base - 1) * 100 if base > 0 else None


def _cap_weighted(rows: pd.DataFrame, metric: str):
    valid = rows.dropna(subset=["market_cap", metric])
    total = valid["market_cap"].sum()
    return (valid["market_cap"] * valid[metric]).sum() / total if total else None


def _margin_change(rows: pd.DataFrame):
    """Revenue-weighted operating margin now minus a year ago, in points."""
    ok = rows[rows["sector_name"] != _NO_OPM_SECTOR].dropna(
        subset=["revenue_qtr", "revenue_then", "opm_qtr", "opm_qtr_year_ago"]
    )
    ok = ok[(ok["opm_qtr"].abs() <= 100) & (ok["opm_qtr_year_ago"].abs() <= 100)]
    # Not meaningful if lenders make up most of the index.
    if ok.empty or ok["revenue_qtr"].sum() < 0.5 * rows["revenue_qtr"].sum():
        return None
    now = (ok["opm_qtr"] * ok["revenue_qtr"]).sum() / ok["revenue_qtr"].sum()
    then = (ok["opm_qtr_year_ago"] * ok["revenue_then"]).sum() / ok["revenue_then"].sum()
    return now - then


def compute_growth(index_key: str, universe: pd.DataFrame = None):
    """`universe` is add_year_ago(snapshot); pass it in when computing many
    indices to avoid re-reading the database each time.
    """
    constituents = index_constituents.get_constituents(index_key)
    if not constituents:
        return None
    if universe is None:
        snapshot = trendlyne_import.get_snapshot()
        if snapshot.empty:
            return None
        universe = add_year_ago(snapshot)
    matched = universe[universe["nse_code"].isin(constituents)]
    if matched.empty:
        return None

    clean = matched[~matched["one_off"]]
    target = trendlyne_import.latest_completed_quarter_end()
    reported = pd.to_datetime(matched["latest_result_quarter_end"], errors="coerce") == target
    excluded = matched[matched["one_off"]]
    return {
        "n_matched": len(matched),
        "n_constituents": len(constituents),
        "n_reported_latest_quarter": int(reported.sum()),
        "revenue_growth": _growth(matched, "revenue_qtr", "revenue_then"),
        "profit_growth": _growth(clean, "net_profit_qtr", "profit_then"),
        "margin_change": _margin_change(matched),
        "has_margins": bool(matched["opm_qtr"].notna().any()),
        "peg_ttm": _cap_weighted(matched, "peg_ttm"),
        "excluded": excluded[["nse_code", "net_profit_qtr", "profit_then"]].to_dict("records"),
    }
