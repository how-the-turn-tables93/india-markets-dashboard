"""'Market cockpit' strip: India VIX, USD/INR, Brent crude, 10Y G-Sec yield,
FII/DII daily net flows, RBI repo rate. Each fetcher is independent and
fails gracefully (returns None) so one broken source doesn't blank the row.
"""
import json

import yfinance as yf

import config
from src import db, macro

try:
    from nsepython import nsefetch
except Exception:  # pragma: no cover
    nsefetch = None

YF_SERIES_PREFIX = "cockpit_yf::"
FII_DII_KEY = "cockpit_fii_dii"


def refresh_yf_cockpit():
    """India VIX, USD/INR, Brent -- single-value daily series via yfinance."""
    out = {}
    for label, ticker in config.COCKPIT_YF_TICKERS.items():
        key = YF_SERIES_PREFIX + ticker
        try:
            last_date = db.get_last_date(key)
            # From the last cached day, so a long gap between refreshes is filled.
            hist = (
                yf.Ticker(ticker).history(start=last_date)
                if last_date
                else yf.Ticker(ticker).history(period="5y")
            )
            if hist is not None and not hist.empty:
                close = hist["Close"].copy()
                close.index = close.index.tz_localize(None)
                db.upsert_series(key, close)
            series = db.read_series(key)
            out[label] = float(series.iloc[-1]) if not series.empty else None
        except Exception:
            series = db.read_series(key)
            out[label] = float(series.iloc[-1]) if not series.empty else None
    return out


def refresh_repo_rate():
    """RBI policy repo rate, scraped from tradingeconomics (headline value)."""
    return macro.scrape_te_latest("interest-rate", store_key="cockpit_repo_rate")


def refresh_gsec_10y():
    """India 10Y government bond yield."""
    return macro.scrape_te_latest("government-bond-yield", store_key="cockpit_gsec_10y")


def refresh_fii_dii():
    """Latest daily FII/DII net buy/sell (₹ crore) from NSE."""
    if nsefetch is None:
        return None
    try:
        data = nsefetch("https://www.nseindia.com/api/fiidiiTradeReact")
    except Exception:
        return None
    if not isinstance(data, list) or not data:
        return None
    out = {}
    for row in data:
        cat = row.get("category")
        try:
            out[cat] = {
                "date": row.get("date"),
                "buy": float(row.get("buyValue")),
                "sell": float(row.get("sellValue")),
                "net": float(row.get("netValue")),
            }
        except (TypeError, ValueError):
            continue
    if out:
        db.set_meta(FII_DII_KEY, json.dumps(out))
    return out


def get_last_fii_dii():
    raw = db.get_meta(FII_DII_KEY)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None
