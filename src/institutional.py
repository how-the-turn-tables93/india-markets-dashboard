"""Institutional activity: today's block deals from NSE's live endpoint.

NSE's insider-trading disclosure endpoint (`corporates-pit`) was also tested
during build-time research, but returned zero rows across every parameter
combination tried (with/without date range, several param-name variants) --
it may be deprecated or require parameters not discoverable without NSE's
own frontend JS. Left out rather than shipping something that always shows
empty; see README. Bulk deals (`historical/bulk-deals`) similarly returned
empty for every variant tried and is omitted for the same reason.

Block deals is a same-day snapshot (not a time series), so it's cached as a
single JSON blob via src.db meta storage rather than the series_data table.
"""
import json

from src import db

try:
    from nsepython import nsefetch
except Exception:  # pragma: no cover
    nsefetch = None

BLOCK_DEALS_META_KEY = "institutional_block_deals"


def refresh_block_deals():
    if nsefetch is None:
        return False
    try:
        data = nsefetch("https://www.nseindia.com/api/block-deal")
        rows = data.get("data", []) if isinstance(data, dict) else []
    except Exception:
        return False

    cleaned = []
    for row in rows:
        try:
            cleaned.append({
                "symbol": row.get("symbol"),
                "session": row.get("session"),
                "last_price": float(row["lastPrice"]) if row.get("lastPrice") is not None else None,
                "pchange": float(row["pchange"]) if row.get("pchange") is not None else None,
                "volume": int(row["totalTradedVolume"]) if row.get("totalTradedVolume") is not None else None,
                "value": float(row["totalTradedValue"]) if row.get("totalTradedValue") is not None else None,
                "last_update": row.get("lastUpdateTime"),
            })
        except (TypeError, ValueError):
            continue

    db.set_meta(BLOCK_DEALS_META_KEY, json.dumps(cleaned))
    return True


def get_block_deals():
    raw = db.get_meta(BLOCK_DEALS_META_KEY)
    if not raw:
        return []
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return []
