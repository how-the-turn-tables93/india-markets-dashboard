"""Index price history (yfinance) and return calculations."""
from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from src import db

RETURN_WINDOWS = {
    "1D": 1,
    "1W": 5,
    "1M": 21,
    "1Y": 252,
    "2Y": 500,
    "5Y": 1230,
}


def series_key(ticker: str) -> str:
    return f"index_price::{ticker}"


def refresh_index(ticker: str):
    """Incrementally fetch missing daily closes for one ticker into the cache."""
    key = series_key(ticker)
    last_date = db.get_last_date(key)
    try:
        if last_date is None:
            hist = yf.Ticker(ticker).history(period="5y")
        else:
            start = (pd.Timestamp(last_date) + timedelta(days=1)).strftime("%Y-%m-%d")
            if pd.Timestamp(start) > pd.Timestamp(date.today()):
                return True
            hist = yf.Ticker(ticker).history(start=start)
        if hist is None or hist.empty:
            return last_date is not None  # ok if we already had data, just no new rows
        close = hist["Close"].copy()
        close.index = close.index.tz_localize(None)
        db.upsert_series(key, close)
        return True
    except Exception:
        return last_date is not None


def refresh_all_indices(index_list):
    results = {}
    for idx in index_list:
        results[idx["key"]] = refresh_index(idx["ticker"])
    return results


def get_price_series(ticker: str) -> pd.Series:
    return db.read_series(series_key(ticker))


def compute_returns(ticker: str, custom_range=None, snapshot=None):
    """Return dict of period -> pct return (float, e.g. 3.2 for +3.2%), plus
    'custom' if custom_range=(start_date, end_date) is given. Missing data ->
    None for that period rather than raising.

    If `snapshot` (a src.fundamentals index_snapshot dict) is given, its
    change_1d/1w/1m/1y values are used in preference to figures derived from
    the local yfinance close cache -- NSE's own snapshot is more precise and
    doesn't depend on how much history we've backfilled yet. 2Y/5Y/custom
    always come from the local price cache since NSE's snapshot doesn't
    cover those horizons.
    """
    prices = get_price_series(ticker)
    out = {p: None for p in RETURN_WINDOWS}
    out["custom"] = None
    out["last_price"] = None
    out["last_date"] = None

    if not prices.empty:
        prices = prices.sort_index()
        out["last_price"] = float(prices.iloc[-1])
        out["last_date"] = prices.index[-1].date().isoformat()
        for label, n_bars in RETURN_WINDOWS.items():
            if len(prices) > n_bars:
                base = prices.iloc[-(n_bars + 1)]
                if base:
                    out[label] = (prices.iloc[-1] / base - 1) * 100
        if custom_range:
            start, end = custom_range
            window = prices.loc[pd.Timestamp(start):pd.Timestamp(end)]
            if len(window) >= 2 and window.iloc[0]:
                out["custom"] = (window.iloc[-1] / window.iloc[0] - 1) * 100

    if snapshot:
        if snapshot.get("change_1d") is not None:
            out["1D"] = snapshot["change_1d"]
        if snapshot.get("change_1w") is not None:
            out["1W"] = snapshot["change_1w"]
        if snapshot.get("change_1m") is not None:
            out["1M"] = snapshot["change_1m"]
        if snapshot.get("change_1y") is not None:
            out["1Y"] = snapshot["change_1y"]
        if snapshot.get("last") is not None:
            out["last_price"] = snapshot["last"]

    return out
