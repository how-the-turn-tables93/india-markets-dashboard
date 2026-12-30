"""Index-level snapshot: PE, P/BV, dividend yield, 1D/1W/1M/1Y returns and
advance/decline breadth, all from NSE's live `allIndices` endpoint in a
*single* HTTP call covering every index NSE publishes. This is both more
accurate than deriving these from daily closes and far lighter on network
than pulling per-index history, which is why it's the primary source for
short-horizon returns and valuation; yfinance (src/indices.py) is only used
for 2Y/5Y/custom-range returns and charts, which NSE's snapshot doesn't cover.
"""
import pandas as pd

from src import db

try:
    from nsepython import nsefetch
except Exception:  # pragma: no cover
    nsefetch = None

def refresh_fundamentals_snapshot(index_list):
    """Single call to NSE's allIndices endpoint; stores a full snapshot row
    per tracked index (matched by nse_name). Returns True on success, False if the endpoint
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

    db.upsert_index_snapshot(snapshot_rows)
    return True


def get_snapshot(nse_name: str):
    """Returns the cached dict for one index (or None if never fetched)."""
    if not nse_name:
        return None
    return db.read_index_snapshot(nse_name)
