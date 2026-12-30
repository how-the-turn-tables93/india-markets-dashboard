"""Index constituent lists from NSE's free archive CSVs (Symbol/Company/
Industry/ISIN -- no weights; see src/index_growth.py for how weighting is
approximated). These lists change rarely, so they're only re-fetched once
per calendar day rather than on every Refresh Data click.
"""
from datetime import date

import pandas as pd
import requests

import config
from src import db

HEADERS = {"User-Agent": config.USER_AGENT}
_LAST_FETCHED_META_KEY = "index_constituents_last_fetched_date"


def fetch_constituents(index_key: str):
    filename = config.INDEX_CONSTITUENT_FILES.get(index_key)
    if not filename:
        return None
    url = config.INDEX_CONSTITUENTS_BASE_URL + filename
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        df = pd.read_csv(pd.io.common.StringIO(resp.text))
        symbols = sorted(set(df["Symbol"].astype(str).str.strip()))
        db.replace_index_constituents(index_key, symbols)
        return symbols
    except Exception:
        return None


def refresh_all(force: bool = False):
    """Refreshes every configured index's constituent list, at most once
    per day unless force=True. Returns {index_key: symbol_count_or_None}.
    """
    today = date.today().isoformat()
    keys = list(config.INDEX_CONSTITUENT_FILES)
    if not force and db.get_meta(_LAST_FETCHED_META_KEY) == today:
        keys = [k for k in keys if not get_constituents(k)]
    results = {}
    for index_key in keys:
        symbols = fetch_constituents(index_key)
        results[index_key] = len(symbols) if symbols else None
    db.set_meta(_LAST_FETCHED_META_KEY, today)
    return results


def get_constituents(index_key: str) -> list[str]:
    return db.read_index_constituents(index_key)
