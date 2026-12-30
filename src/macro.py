"""Macro & high-frequency indicator fetchers.

CPI, WPI, IIP, electricity, GDP and unemployment come with full history from
MOSPI's official API (src/mospi.py). PMI, bank credit and car sales have no
such feed: their past values are loaded once from seed/macro_history.csv and
new readings come from tradingeconomics, as below.

Source for those: tradingeconomics.com's per-indicator pages. Their `<meta
name="description">` tag reliably states the latest reading in plain English
("X percent in <Month> from Y percent in <Month> of <Year>", "increased X
percent in <Month> of <Year> over the same month in the previous year", etc).
That sentence is parsed rather than any private API, so this is inherently a
"latest reading" scrape, not a bulk historical download -- there is no free
bulk API for these series. Each refresh appends one dated data point to our
own cache (src.db), so **history builds up locally from the day this
dashboard is first run onward**; it is not backfilled 5 years on day one.

Every fetcher is isolated in its own try/except: a broken page (site
redesign, throttling) makes that one indicator show "unavailable" rather
than breaking the section or the app.
"""
import os
import re
from datetime import date

import pandas as pd
import requests

import config
from src import db, mospi

SEED_PATH = os.path.join(os.path.dirname(config.__file__), "seed", "macro_history.csv")
_SEED_VERSION = "1"  # bump after editing the seed file

HEADERS = {"User-Agent": config.USER_AGENT}

MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["January", "February", "March", "April", "May", "June",
         "July", "August", "September", "October", "November", "December"]
    )
}
QUARTER_END_MONTH = {"first": 3, "second": 6, "third": 9, "fourth": 12}

TE_SERIES_PREFIX = "macro_te::"


def _series_key(store_key: str) -> str:
    return TE_SERIES_PREFIX + store_key


def _period_to_date(month_word: str, year: int) -> pd.Timestamp:
    month_word = month_word.lower()
    if month_word in QUARTER_END_MONTH:
        return pd.Timestamp(year=year, month=QUARTER_END_MONTH[month_word], day=1) + pd.offsets.MonthEnd(0)
    month_num = MONTHS.get(month_word.capitalize())
    if not month_num:
        return None
    return pd.Timestamp(year=year, month=month_num, day=1) + pd.offsets.MonthEnd(0)


def _fetch_meta_description(slug: str) -> str:
    url = f"https://tradingeconomics.com/india/{slug}"
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    m = re.search(r'name="description" content="([^"]+)"', resp.text)
    return m.group(1) if m else ""


# Patterns tried in order against the meta description. Each returns
# (value, period_word, year) via named groups value/period/year, with an
# optional 'yoy' flag hinted by pattern choice (all of these ARE yoy/latest
# reading style except the "from ... of <year>" one, which is MoM vs the
# immediately preceding month).
_PATTERNS = [
    # "increased/expanded/decreased/contracted [to] 7.30 percent in June of 2026 over the same month/quarter ... previous year"
    re.compile(
        r"(?:increased|expanded|decreased|contracted|rose|fell)(?: to)? (?P<value>-?[\d.]+) percent "
        r"in (?:the )?(?P<period>[A-Za-z]+)(?: quarter)? of (?P<year>\d{4}) over the same"
    ),
    # "remained unchanged at 5.50 percent in June" (no year -> assume most recent occurrence not in the future)
    re.compile(
        r"remained unchanged at (?P<value>-?[\d.]+) percent in (?P<period>[A-Za-z]+)"
    ),
    # "X percent in June from Y percent in May of 2026" (level/MoM style; year applies to the *prior* month)
    re.compile(
        r"(?P<value>-?[\d.]+) (?:percent|points) in (?P<period>[A-Za-z]+) from "
        r"(?P<prior_value>-?[\d.]+) (?:percent|points) in (?P<prior_period>[A-Za-z]+) of (?P<year>\d{4})"
    ),
    # "increased to 142996.07 Gigawatt-hour in May from 137001.32 ... in April of 2026"
    re.compile(
        r"to (?P<value>-?[\d.]+) [A-Za-z-]+ in (?P<period>[A-Za-z]+) from "
        r"(?P<prior_value>-?[\d.]+) [A-Za-z-]+ in (?P<prior_period>[A-Za-z]+) of (?P<year>\d{4})"
    ),
    # "was last recorded at 5.25 percent" (no period given -> use today)
    re.compile(r"last recorded at (?P<value>-?[\d.]+) percent"),
]


def _resolve_year(period_word: str, explicit_year):
    if explicit_year:
        return int(explicit_year)
    today = date.today()
    month_num = MONTHS.get(period_word.capitalize())
    if month_num and month_num > today.month:
        return today.year - 1
    return today.year


def _parse_latest(description: str):
    """Returns (value, period_date, prior_value_or_None, prior_period_date_or_None).
    A handful of TE phrasings state both the latest AND the immediately
    preceding reading in one sentence -- when present, the prior point is
    captured too so a MoM/QoQ "vs prior period" figure is available
    immediately, without waiting for a second refresh weeks later.
    """
    for pat in _PATTERNS:
        m = pat.search(description)
        if not m:
            continue
        gd = m.groupdict()
        value = float(gd["value"])
        period_word = gd.get("period")
        prior_word = gd.get("prior_period")
        prior_value = float(gd["prior_value"]) if gd.get("prior_value") else None

        if prior_word and gd.get("year"):
            # "year" in these patterns attaches to the *prior* period.
            prior_year = int(gd["year"])
            prior_date = _period_to_date(prior_word, prior_year)
            period_num = MONTHS.get((period_word or "").capitalize())
            prior_num = MONTHS.get(prior_word.capitalize())
            period_year = prior_year + 1 if (period_num and prior_num and period_num < prior_num) else prior_year
            period_date = _period_to_date(period_word, period_year)
        elif period_word:
            year = _resolve_year(period_word, gd.get("year"))
            period_date = _period_to_date(period_word, year)
            prior_date = None
        else:
            period_date = pd.Timestamp(date.today())
            prior_date = None

        if period_date is None:
            continue
        return value, period_date, prior_value, prior_date
    return None, None, None, None


def scrape_te_latest(slug: str, store_key: str):
    """Fetch + parse the latest reading for a tradingeconomics/india/<slug>
    page, store it (and the prior period's reading, when the page states one)
    dated to its release period, and return
    {'value': float, 'period': 'YYYY-MM-DD'} or None on failure.
    """
    try:
        description = _fetch_meta_description(slug)
        value, period_date, prior_value, prior_date = _parse_latest(description)
        if value is None:
            return None
        points = {period_date: value}
        if prior_value is not None and prior_date is not None:
            points[prior_date] = prior_value
        db.upsert_series(_series_key(store_key), pd.Series(points))
        return {"value": value, "period": period_date.date().isoformat()}
    except Exception:
        return None


def get_history(store_key: str) -> pd.Series:
    return db.read_series(_series_key(store_key))


# ---------------------------------------------------------------------------
# One fetcher per registered indicator (config.MACRO_INDICATORS keys).
# Indicators with no known reliable free slug return None immediately and
# are surfaced as "unavailable" in the UI -- see README for the full list.
# ---------------------------------------------------------------------------
_TE_SLUGS = {
    "gdp_growth": "gdp-growth-annual",
    "cpi_inflation": "inflation-cpi",
    "wpi_inflation": "producer-prices-change",
    "iip_growth": "industrial-production",
    "pmi_manufacturing": "manufacturing-pmi",
    "pmi_services": "services-pmi",
    "credit_growth": "loan-growth",
    "car_sales_growth": "car-registrations",
    "unemployment_rate": "unemployment-rate",
}
# No reliable free tradingeconomics (or other) slug found for these during
# build-time testing; left unimplemented deliberately rather than guessing.
_UNAVAILABLE = {"core_cpi_inflation", "isp_growth"}


def refresh_indicator(key: str):
    if key in _UNAVAILABLE:
        return None
    slug = _TE_SLUGS.get(key)
    if not slug:
        return None
    return scrape_te_latest(slug, store_key=key)


def refresh_all_indicators():
    from_mospi = mospi.refresh(_series_key)
    for indicator in config.MACRO_INDICATORS:
        if indicator["key"] not in from_mospi:
            refresh_indicator(indicator["key"])


def load_seed():
    """Loads the past values for series with no history feed, once per seed
    version. Seed values are final prints, so they replace any early ones.
    """
    if db.get_meta("macro_seed_version") == _SEED_VERSION or not os.path.exists(SEED_PATH):
        return
    seed = pd.read_csv(SEED_PATH, parse_dates=["date"])
    for key, rows in seed.groupby("key"):
        db.upsert_series(_series_key(key), rows.set_index("date")["value"])
    db.set_meta("macro_seed_version", _SEED_VERSION)


def get_indicator_history(key: str) -> pd.Series:
    return get_history(key)


def get_latest_and_yoy(key: str, is_level: bool = False):
    """Back-compat wrapper -- see get_period_changes(). Kept for callers that
    only want (latest_value, latest_period, yoy)."""
    latest_value, latest_period, _prior, yoy = get_period_changes(key, is_level)
    return latest_value, latest_period, yoy


def get_period_changes(key: str, is_level: bool = False):
    """Returns (latest_value, latest_period_iso, prior_period_change, yoy_change).

    For level-style indicators (electricity generation, car registrations),
    both changes are relative % growth. For rate/index-style indicators
    (already-YoY % figures like CPI/WPI/IIP/credit growth, or index-point
    figures like PMI), both changes are the plain difference in the metric's
    own unit (percentage points / index points) vs. showing a relative %
    change of a %, which reads as "inflation eased 0.45pp" rather than the
    more confusing "inflation fell 11% MoM".

    `prior_period_change` compares to the immediately preceding reading in
    our local history (labeled MoM or QoQ in the UI depending on the
    indicator's frequency); `yoy_change` compares to the reading from ~12
    months ago. Either can be None if we don't have that comparison point
    yet -- history builds up locally over time, though many indicators now
    get an instant prior-period point from the same scrape (see
    scrape_te_latest), so MoM/QoQ is often available from the first refresh.
    """
    hist = get_history(key).sort_index()
    if hist.empty:
        return None, None, None, None
    latest_value = float(hist.iloc[-1])
    latest_period = hist.index[-1].date().isoformat()

    def _change(base_value):
        if base_value is None:
            return None
        if is_level:
            return (latest_value / base_value - 1) * 100 if base_value else None
        return latest_value - base_value

    # Only compare with the previous point if it really is the previous period.
    prior_change = None
    if len(hist) >= 2:
        gap_ok = 100 if key == "gdp_growth" else 45
        if (hist.index[-1] - hist.index[-2]).days <= gap_ok:
            prior_change = _change(float(hist.iloc[-2]))

    cutoff = hist.index[-1] - pd.Timedelta(days=380)
    floor = hist.index[-1] - pd.Timedelta(days=350)
    yoy_window = hist.loc[cutoff:floor]
    yoy_change = _change(float(yoy_window.iloc[-1])) if not yoy_window.empty else None

    return latest_value, latest_period, prior_change, yoy_change
