"""Real, constituent-weighted revenue/PAT growth per index, combining:
  - the index's official constituent list (src/index_constituents.py, NSE)
  - each constituent's growth figures and market cap (src/trendlyne_import.py)

Weighting caveat: NSE's indices are *free-float* market-cap weighted, but
free-float weights aren't published anywhere free in bulk. Total market cap
(what Trendlyne's export gives per stock) is used as the weighting proxy
instead -- this over-weights companies with large promoter/government
holdings relative to their true index weight (e.g. PSU banks, some
conglomerates). Directionally right, not exact.

Also reports how many matched constituents have actually reported the most
recently completed calendar quarter (vs. still showing an older quarter's
figures) -- since growth figures blend whatever quarter each constituent
last reported, this tells you how "current" that blend really is.

Returns None wherever there's no constituent list (SENSEX -- no free BSE
source found) or no Trendlyne import yet, so callers can fall back to the
price/PE-derived approximation.
"""
import pandas as pd

from src import index_constituents, trendlyne_import

_METRICS = [
    "revenue_yoy_growth", "net_profit_yoy_growth",
    "revenue_qoq_growth", "net_profit_qoq_growth",
    "peg_ttm", "roe_annual",
]


def compute_weighted_growth(index_key: str):
    constituents = index_constituents.get_constituents(index_key)
    if not constituents:
        return None

    universe = trendlyne_import.get_snapshot()
    if universe.empty:
        return None

    matched = universe[universe["nse_code"].isin(constituents)]
    if matched.empty:
        return None

    # Coverage is a simple constituent count, not a weight-based figure --
    # computing true index-weight coverage would need market caps for the
    # *unmatched* constituents too, which we don't have.
    result = {
        "n_matched": len(matched),
        "n_constituents": len(constituents),
    }

    for metric in _METRICS:
        valid = matched.dropna(subset=["market_cap", metric])
        if valid.empty or valid["market_cap"].sum() == 0:
            result[metric] = None
            continue
        result[metric] = (valid["market_cap"] * valid[metric]).sum() / valid["market_cap"].sum()

    target_quarter = trendlyne_import.latest_completed_quarter_end()
    reported = pd.to_datetime(matched["latest_result_quarter_end"], errors="coerce") == target_quarter
    result["target_quarter_end"] = target_quarter.date().isoformat()
    result["n_reported_latest_quarter"] = int(reported.sum())

    return result
