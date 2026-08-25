"""Index-level snapshot: PE, P/BV, dividend yield, 1D/1W/1M/1Y returns and
advance/decline breadth, all from NSE's live `allIndices` endpoint in a
*single* HTTP call covering every index NSE publishes. This is both more
accurate than deriving these from daily closes and far lighter on network
than pulling per-index history, which is why it's the primary source for
short-horizon returns and valuation; yfinance (src/indices.py) is only used
for 2Y/5Y/custom-range returns and charts, which NSE's snapshot doesn't cover.

We also persist each day's PE reading into the generic series_data cache
(via src.db) so an approximate index earnings-growth trend can be derived
over time -- see approx_growth_and_peg().
"""
import pandas as pd

from src import db

try:
    from nsepython import nsefetch
except Exception:  # pragma: no cover
    nsefetch = None

PE_KEY_PREFIX = "index_pe::"


def _pe_key(nse_name: str) -> str:
    return PE_KEY_PREFIX + nse_name


def refresh_fundamentals_snapshot(index_list):
    """Single call to NSE's allIndices endpoint; stores a full snapshot row
    per tracked index (matched by nse_name) plus a dated PE reading for the
    approx-growth trend. Returns True on success, False if the endpoint
    couldn't be reached (caller should treat fundamentals as unavailable
    this refresh and keep showing the last cached snapshot).
    """
    if nsefetch is None:
        return False
    try:
        data = nsefetch("https://www.nseindia.com/api/allIndices")
        rows = data.get("data", []) if isinstance(data, dict) else []
    except Exception:
        return False
    if not rows:
        return False

    by_name = {row.get("index"): row for row in rows}
    now_iso = pd.Timestamp.now().isoformat(timespec="seconds")
    today = pd.Timestamp.now().normalize()
    snapshot_rows = []
    for idx in index_list:
        nse_name = idx.get("nse_name")
        if not nse_name or nse_name not in by_name:
            continue
        row = by_name[nse_name]

        def _f(key):
            val = row.get(key)
            try:
                return float(val) if val not in (None, "", "-") else None
            except (TypeError, ValueError):
                return None

        last = _f("last")
        one_wk_ago = _f("oneWeekAgoVal")
        pe = _f("pe")
        snapshot_rows.append({
            "nse_name": nse_name,
            "last": last,
            "pe": pe,
            "pb": _f("pb"),
            "dy": _f("dy"),
            "change_1d": _f("percentChange"),
            "change_1w": ((last / one_wk_ago - 1) * 100) if last and one_wk_ago else None,
            "change_1m": _f("perChange30d"),
            "change_1y": _f("perChange365d"),
            "advances": row.get("advances"),
            "declines": row.get("declines"),
            "unchanged": row.get("unchanged"),
            "year_high": _f("yearHigh"),
            "year_low": _f("yearLow"),
            "asof": now_iso,
        })
        if pe:
            db.upsert_series(_pe_key(nse_name), pd.Series({today: pe}))

    db.upsert_index_snapshot(snapshot_rows)
    return True


def get_snapshot(nse_name: str):
    """Returns the cached dict for one index (or None if never fetched)."""
    if not nse_name:
        return None
    return db.read_index_snapshot(nse_name)


def approx_growth_and_peg(nse_name: str, price_series: pd.Series):
    """Approximate YoY 'earnings growth' using an EPS proxy = Price / PE,
    computed at two points: today, and ~1yr ago (nearest self-accumulated PE
    snapshot to that date, matched against the actual index price on/near
    that date from `price_series`). PEG = current PE / approx growth %.

    Returns (approx_growth_pct, peg, note). Growth/PEG are None until at
    least ~1yr of daily PE snapshots has accumulated locally, since NSE
    doesn't publish a free historical PE series -- this dashboard builds its
    own from the day it's first run.
    """
    if not nse_name or price_series is None or price_series.empty:
        return None, None, None

    pe_series = db.read_series(_pe_key(nse_name)).sort_index()
    if pe_series.empty:
        return None, None, None

    current_pe = float(pe_series.iloc[-1])
    current_date = pe_series.index[-1]
    price_upto_now = price_series.loc[:current_date]
    if current_pe <= 0 or price_upto_now.empty:
        return None, None, None
    price_now = float(price_upto_now.iloc[-1])
    eps_now = price_now / current_pe

    cutoff = current_date - pd.Timedelta(days=365)
    prior_pe = pe_series.loc[:cutoff]
    if prior_pe.empty:
        return None, None, "Accumulating history — approx. growth appears once ~1yr of daily PE snapshots exist"

    pe_year_ago_date = prior_pe.index[-1]
    pe_year_ago = float(prior_pe.iloc[-1])
    price_at_that_date = price_series.loc[:pe_year_ago_date]
    if pe_year_ago <= 0 or price_at_that_date.empty:
        return None, None, "Approx. growth unavailable — insufficient anchored price history"

    eps_year_ago = float(price_at_that_date.iloc[-1]) / pe_year_ago
    if eps_year_ago <= 0:
        return None, None, None

    growth_pct = (eps_now / eps_year_ago - 1) * 100
    peg = current_pe / growth_pct if growth_pct else None
    note = "Approximation: EPS proxy = Price ÷ PE, growth = YoY change in that proxy"
    return growth_pct, peg, note
