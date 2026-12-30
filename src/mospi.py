"""Official monthly/quarterly history from MOSPI's free API
(api.mospi.gov.in): CPI, WPI, IIP, electricity generation, GDP and the PLFS
unemployment rate. Each series is fetched independently; refresh() returns
the keys that succeeded so the caller can fall back for the others.
"""
from datetime import date

import pandas as pd
import requests

import config
from src import db

BASE = "https://api.mospi.gov.in/api/"
HEADERS = {"User-Agent": config.USER_AGENT}
MONTHS = ["January", "February", "March", "April", "May", "June",
          "July", "August", "September", "October", "November", "December"]


def _get(path: str, **params) -> list:
    """All pages of one query."""
    rows, page = [], 1
    while True:
        resp = requests.get(BASE + path, headers=HEADERS, timeout=40,
                            params={**params, "Format": "JSON", "limit": 100, "page": page})
        resp.raise_for_status()
        body = resp.json()
        rows += body.get("data") or []
        if page >= body.get("meta_data", {}).get("totalPages", 1):
            return rows
        page += 1


def _month_end(year, month: str) -> pd.Timestamp:
    return pd.Timestamp(year=int(year), month=MONTHS.index(month) + 1, day=1) + pd.offsets.MonthEnd(0)


def _years():
    return (date.today().year - 1, date.today().year)


def _cpi():
    out = {}
    for year in _years():
        rows = _get("cpi/getCPIData", base_year=2024, series="Current", year=year,
                    sector_code=3, division_code=0, state_code=1)
        for r in rows:
            if r["state"] == "All India" and not r["group"] and r["inflation"] not in (None, ""):
                out[_month_end(r["year"], r["month"])] = float(r["inflation"])
    # The 2024-base series has no year-on-year rate for 2025; use the old base
    # for the last months of 2025, which the charts and comparisons still need.
    if date.today().year - 1 == 2025:
        for month in (11, 12):
            rows = _get("cpi/getCPIIndex", base_year=2012, series="Current", year=2025,
                        month_code=month, sector_code=3, state_code=99, group_code=0)
            for r in rows[:1]:
                out[_month_end(2025, MONTHS[month - 1])] = float(r["inflation"])
    return out


def _wpi():
    index = {}
    this_year = date.today().year
    for year in (this_year - 2, this_year - 1, this_year):
        for r in _get("wpi/getWpiRecords", base_year="2022-23", year=year,
                      major_group_code=1000000000):
            index[(int(r["year"]), r["month"])] = float(r["index_value"])
    return {
        _month_end(y, m): (value / index[(y - 1, m)] - 1) * 100
        for (y, m), value in index.items() if (y - 1, m) in index
    }


def _iip(sub_category=None):
    out = {}
    for year in _years():
        query = dict(base_year="2022-23", frequency="Monthly", year=year)
        if sub_category is None:
            query["type"] = "General"
        for r in _get("iip/getIIPData", **query):
            wanted = (r["type"] == "General" if sub_category is None
                      else r.get("sub_category") == sub_category)
            if wanted and r["growth_rate"] not in (None, ""):
                out[_month_end(r["year"], r["month"])] = float(r["growth_rate"])
    return out


def _gdp():
    out = {}
    rows = _get("nas/getNASData", base_year="2022-23", series="Current",
                frequency_code=2, indicator_code=22)
    for r in rows:
        start = int(r["year"][:4])  # financial year, April-March
        quarter = int(r["quarter"][1])
        year, month = (start + 1, 3) if quarter == 4 else (start, 3 * quarter + 3)
        out[_month_end(year, MONTHS[month - 1])] = float(r["constant_price"])
    return out


def _unemployment():
    out = {}
    for year in _years():
        rows = _get("plfs/getData", indicator_code=3, frequency_code=3, year=year,
                    gender_code=3, state_code=99, sector_code=3, age_code=1)
        for r in rows:
            out[_month_end(r["year"], r["month"])] = float(r["value"])
    return out


_FETCHERS = {
    "cpi_inflation": _cpi,
    "wpi_inflation": _wpi,
    "iip_growth": _iip,
    "electricity_growth": lambda: _iip("Electricity"),
    "gdp_growth": _gdp,
    "unemployment_rate": _unemployment,
}


def refresh(series_key) -> set:
    """`series_key(name)` gives the cache key for an indicator."""
    done = set()
    for name, fetch in _FETCHERS.items():
        try:
            points = fetch()
        except Exception:
            continue
        if points:
            db.upsert_series(series_key(name), pd.Series(points, dtype=float))
            done.add(name)
    return done
