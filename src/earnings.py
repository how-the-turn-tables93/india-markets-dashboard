"""NIFTY 500 earnings-release monitor.

NSE exposes a purpose-built `corporates-financial-results` feed, but it
proved stale/cached in testing (didn't include recent-day filings even with
explicit date-range params). Its general-purpose `corporate-announcements`
feed *is* live/current, but announcement categories don't cleanly separate
"quarterly results" from other board-meeting outcomes (dividends, M&A,
etc.) -- so "Outcome of Board Meeting" is used as a *candidate* filter, and
each candidate is cross-validated by checking whether screener.in's
quarterly-results table for that symbol was in fact updated very recently.
This also solves step 2: getting the actual revenue/PAT figures, since NSE's
list endpoint never carries the numbers themselves (only filing metadata),
and per-filing XBRL parsing isn't reliably available for free. Scoped to
only same-window candidates (typically a handful to a few dozen companies
per day), not all 500, to keep scraping light.
"""
import io
import re
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
import bs4

import config
from src import db

try:
    from nsepython import nsefetch
except Exception:  # pragma: no cover
    nsefetch = None

HEADERS = {"User-Agent": config.USER_AGENT}
MAX_SCREENER_LOOKUPS_PER_REFRESH = 40
NSE_ANNOUNCEMENTS_ENDPOINT = "https://www.nseindia.com/api/corporate-announcements?index=equities"
RESULT_CANDIDATE_SUBJECTS = {"Outcome of Board Meeting", "Financial Results"}


def get_nifty500_symbols() -> set:
    try:
        resp = requests.get(config.NIFTY500_CONSTITUENTS_URL, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text))
        return set(df["Symbol"].astype(str).str.strip())
    except Exception:
        return set()


def _parse_broadcast_dt(raw: str):
    # NSE format: '25-Jun-2026 16:39:17'
    try:
        return datetime.strptime(raw, "%d-%b-%Y %H:%M:%S")
    except (ValueError, TypeError):
        return None


def fetch_result_candidates(window_hours: int = None):
    """List of {symbol, company_name, filing_dt, relating_to} candidates:
    NIFTY 500 companies with a board-meeting-outcome/results-tagged
    announcement in the last `window_hours`. Not every candidate is
    actually a results filing (board meetings also approve dividends, M&A,
    etc.) -- callers should cross-validate against screener.in before
    treating one as confirmed (see build_earnings_summaries).
    """
    window_hours = window_hours or config.EARNINGS_WINDOW_HOURS
    if nsefetch is None:
        return []
    date_to = datetime.now()
    date_from = date_to - timedelta(hours=window_hours)
    url = (
        f"{NSE_ANNOUNCEMENTS_ENDPOINT}&from_date={date_from.strftime('%d-%m-%Y')}"
        f"&to_date={date_to.strftime('%d-%m-%Y')}"
    )
    try:
        rows = nsefetch(url)
    except Exception:
        return []
    if not isinstance(rows, list):
        return []

    nifty500 = get_nifty500_symbols()
    out = []
    for row in rows:
        symbol = row.get("symbol")
        if not symbol or (nifty500 and symbol not in nifty500):
            continue
        if row.get("desc") not in RESULT_CANDIDATE_SUBJECTS:
            continue
        dt = _parse_broadcast_dt(row.get("an_dt") or row.get("dt"))
        if not dt or dt < date_from:
            continue
        out.append({
            "symbol": symbol,
            "company_name": row.get("sm_name"),
            "filing_dt": dt,
            "relating_to": row.get("desc"),
        })
    out.sort(key=lambda r: r["filing_dt"], reverse=True)
    # de-dupe: keep only the most recent announcement per symbol
    seen = set()
    deduped = []
    for row in out:
        if row["symbol"] in seen:
            continue
        seen.add(row["symbol"])
        deduped.append(row)
    return deduped


def _scrape_screener_quarter(symbol: str):
    """Returns (sales_row, net_profit_row) as lists aligned to the same
    quarter-label header, most-recent quarter last. None on failure.
    """
    for variant in ("consolidated/", ""):
        url = f"https://www.screener.in/company/{symbol}/{variant}"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                continue
            soup = bs4.BeautifulSoup(resp.text, "lxml")
            section = soup.find("section", {"id": "quarters"})
            if not section:
                continue
            table = section.find("table")
            if not table:
                continue
            rows = table.find_all("tr")
            headers_row = [c.get_text(strip=True) for c in rows[0].find_all(["th", "td"])][1:]
            sales, net_profit = None, None
            for row in rows[1:]:
                cells = [c.get_text(strip=True) for c in row.find_all(["th", "td"])]
                if not cells:
                    continue
                label = cells[0].rstrip("+").strip()
                if label == "Sales":
                    sales = cells[1:]
                elif label == "Net Profit":
                    net_profit = cells[1:]
            if sales and net_profit:
                return headers_row, sales, net_profit
        except Exception:
            continue
    return None


def _to_number(s: str):
    try:
        return float(s.replace(",", "").replace("%", "").strip())
    except (ValueError, AttributeError):
        return None


def _pct_change(new, old):
    if new is None or old in (None, 0):
        return None
    return (new / old - 1) * 100


_QUARTER_HEADER_MONTHS = {m[:3]: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
)}


def _parse_quarter_header(label: str):
    """'Jun 2026' -> date(2026, 6, 30)-ish end-of-month timestamp, or None."""
    m = re.match(r"([A-Za-z]{3})[a-z]* (\d{4})", label.strip())
    if not m:
        return None
    mon = _QUARTER_HEADER_MONTHS.get(m.group(1))
    if not mon:
        return None
    return pd.Timestamp(year=int(m.group(2)), month=mon, day=1) + pd.offsets.MonthEnd(0)


def build_earnings_summaries(candidates: list[dict]):
    """For each candidate, look up screener's quarterly Sales/Net Profit
    table. A candidate is only kept if screener's most recent column is a
    quarter that plausibly just reported (within the last ~60 days) --
    this both confirms the NSE announcement really was a results filing
    (vs. some other board-meeting outcome) and supplies the QoQ/YoY figures
    in one scrape. Capped at MAX_SCREENER_LOOKUPS_PER_REFRESH lookups so a
    busy reporting day doesn't trigger an excessive scrape burst.
    """
    rows_to_store = []
    for candidate in candidates[:MAX_SCREENER_LOOKUPS_PER_REFRESH]:
        symbol = candidate["symbol"]
        result = _scrape_screener_quarter(symbol)
        if not result:
            continue
        headers_row, sales, net_profit = result
        latest_quarter_end = _parse_quarter_header(headers_row[-1]) if headers_row else None
        if not latest_quarter_end or (pd.Timestamp.now() - latest_quarter_end) > pd.Timedelta(days=60):
            continue  # not actually a fresh results filing -- skip (unconfirmed)

        record = {
            "symbol": symbol,
            "filing_key": candidate["filing_dt"].isoformat(),
            "company_name": candidate.get("company_name") or symbol,
            "filing_datetime": candidate["filing_dt"].isoformat(),
            "relating_to": headers_row[-1] if headers_row else candidate.get("relating_to"),
            "revenue": None, "revenue_qoq": None, "revenue_yoy": None,
            "pat": None, "pat_qoq": None, "pat_yoy": None,
            "source_note": "comparatives unavailable",
        }
        if len(sales) >= 5 and len(net_profit) >= 5:
            rev_now, rev_qoq_base, rev_yoy_base = (
                _to_number(sales[-1]), _to_number(sales[-2]), _to_number(sales[-5])
            )
            pat_now, pat_qoq_base, pat_yoy_base = (
                _to_number(net_profit[-1]), _to_number(net_profit[-2]), _to_number(net_profit[-5])
            )
            record.update({
                "revenue": rev_now,
                "revenue_qoq": _pct_change(rev_now, rev_qoq_base),
                "revenue_yoy": _pct_change(rev_now, rev_yoy_base),
                "pat": pat_now,
                "pat_qoq": _pct_change(pat_now, pat_qoq_base),
                "pat_yoy": _pct_change(pat_now, pat_yoy_base),
                "source_note": "screener.in quarterly table (₹ crore)",
            })
        rows_to_store.append(record)
    db.upsert_earnings(rows_to_store)
    return rows_to_store


def refresh_earnings():
    candidates = fetch_result_candidates()
    if not candidates:
        return []
    return build_earnings_summaries(candidates)


def get_recent_earnings():
    cutoff = (datetime.now() - timedelta(hours=config.EARNINGS_WINDOW_HOURS)).isoformat()
    return db.read_earnings_since(cutoff)


def format_summary_line(row) -> str:
    def fmt_pct(v):
        return f"{v:+.1f}%" if v is not None else "n/a"

    if row.get("revenue") is None:
        return f"{row.get('company_name') or row['symbol']} — comparatives unavailable"
    return (
        f"Revenue ₹{row['revenue']:,.0f} cr (QoQ {fmt_pct(row['revenue_qoq'])}, "
        f"YoY {fmt_pct(row['revenue_yoy'])}) · "
        f"PAT ₹{row['pat']:,.0f} cr (QoQ {fmt_pct(row['pat_qoq'])}, YoY {fmt_pct(row['pat_yoy'])})"
    )
