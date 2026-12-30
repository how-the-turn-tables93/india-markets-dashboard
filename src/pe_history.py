"""5-year index PE history and median, from NSE's daily index close file
(ind_close_all_DDMMYYYY.csv), which lists every NSE index with its P/E.

One reading per completed week (the last trading day of that week) keeps the
first backfill to about 260 small downloads; later refreshes fetch only new
weeks. SENSEX is a BSE index and isn't in the file.
"""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pandas as pd
import requests

import config
from src import db

URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{:%d%m%Y}.csv"
HEADERS = {"User-Agent": config.USER_AGENT}
YEARS = 5
# Below this many weekly readings (of about 260) the median isn't comparable:
# NSE leaves P/E blank when an index's combined earnings are negative.
MIN_WEEKS = 200
_PREFIX = "index_pe_hist::"
_STATE_KEY = "index_pe_history_state"


def _fetch_week(friday: date):
    """Returns (trading_date, {INDEX NAME: pe}) for the last trading day of
    the week ending `friday`, or None if NSE has no file for that week.
    Raises on network/server errors so the week gets retried next refresh.
    """
    for back in range(5):
        day = friday - timedelta(days=back)
        resp = requests.get(URL.format(day), headers=HEADERS, timeout=20)
        if resp.status_code == 404:  # holiday
            continue
        resp.raise_for_status()
        if "Index Name" not in resp.text[:100]:
            raise ValueError(f"unexpected response for {day}")
        df = pd.read_csv(io.StringIO(resp.text))
        pe = pd.to_numeric(df["P/E"], errors="coerce")
        names = df["Index Name"].str.strip().str.upper()
        return day, {n: float(v) for n, v in zip(names, pe) if v > 0}
    return None


def _safe_fetch(friday: date):
    try:
        return True, _fetch_week(friday)
    except Exception:
        return False, None


def refresh(index_list) -> bool:
    """Backfills or tops up the weekly PE history. Returns False if any week
    could not be downloaded (it is retried on the next refresh).
    """
    names = sorted(i["nse_name"] for i in index_list if i.get("nse_name"))
    today = date.today()
    first = today - timedelta(days=365 * YEARS)
    first += timedelta(days=(4 - first.weekday()) % 7)  # first Friday in window

    state = json.loads(db.get_meta(_STATE_KEY) or "{}")
    if state.get("names") == names:
        first = max(first, date.fromisoformat(state["through"]) + timedelta(days=7))

    fridays = []
    while first < today:  # completed weeks only
        fridays.append(first)
        first += timedelta(days=7)
    if not fridays:
        return True

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_safe_fetch, fridays))

    series = {n: {} for n in names}
    through = None
    complete = True
    for friday, (ok, week) in zip(fridays, results):
        complete = complete and ok
        if complete:
            through = friday
        if week:
            day, values = week
            for n in names:
                if n in values:
                    series[n][pd.Timestamp(day)] = values[n]

    for n, points in series.items():
        db.upsert_series(_PREFIX + n, pd.Series(points, dtype=float))
    if through:
        db.set_meta(_STATE_KEY, json.dumps({"names": names, "through": through.isoformat()}))
    return complete


def _window(nse_name: str) -> pd.Series:
    s = db.read_series(_PREFIX + nse_name)
    return s[s.index >= pd.Timestamp(date.today() - timedelta(days=365 * YEARS))]


def percentile(nse_name: str, pe: float):
    """Share (0-100) of the weekly readings in the window that are below
    `pe`, or None where the history is too patchy to compare against.
    """
    if not nse_name or not pe:
        return None
    s = _window(nse_name)
    return float((s < pe).mean() * 100) if len(s) >= MIN_WEEKS else None


def median_pe(nse_name: str):
    """(median PE over the last 5 years, number of weekly readings behind
    it), or (None, 0) if there is no history for this index.
    """
    if not nse_name:
        return None, 0
    s = _window(nse_name)
    if s.empty:
        return None, 0
    return float(s.median()), len(s)
