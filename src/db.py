"""SQLite-backed cache. Every time series the app pulls (index prices, macro
indicators, cockpit series, fundamentals snapshots) is stored keyed by
(series_key, date) so refreshes can be incremental: only dates after the last
cached one are re-fetched.

Storage backend: local SQLite file by default, or Turso (libSQL) when
TURSO_DATABASE_URL/TURSO_AUTH_TOKEN are configured -- see _turso_credentials().
Local SQLite is fine on your own machine (the file just sits on disk), but
Streamlit Community Cloud does not guarantee local files survive an app
reboot -- confirmed by Streamlit's own docs and multiple reports of exactly
this happening. Turso's embedded-replica mode keeps a fast local read
replica (in `data/`) while every write goes straight to Turso's persistent
remote copy, so a fresh container just re-syncs the replica from there on
its next cold start instead of starting empty. See README for setup.
"""
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

import pandas as pd

import config

try:
    import libsql
except ImportError:  # pragma: no cover -- optional dependency, local-only installs
    libsql = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS series_data (
    series_key TEXT NOT NULL,
    date TEXT NOT NULL,
    value REAL,
    PRIMARY KEY (series_key, date)
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS news_items (
    link TEXT PRIMARY KEY,
    source TEXT,
    title TEXT,
    published TEXT,
    sentiment_label TEXT,
    sentiment_score REAL,
    fetched_at TEXT
);

CREATE TABLE IF NOT EXISTS index_constituents (
    index_key TEXT NOT NULL,
    symbol TEXT NOT NULL,
    PRIMARY KEY (index_key, symbol)
);

CREATE TABLE IF NOT EXISTS index_snapshot (
    nse_name TEXT PRIMARY KEY,
    last REAL,
    pe REAL,
    pb REAL,
    dy REAL,
    change_1d REAL,
    change_1w REAL,
    change_1m REAL,
    change_1y REAL,
    advances INTEGER,
    declines INTEGER,
    unchanged INTEGER,
    year_high REAL,
    year_low REAL,
    asof TEXT
);

CREATE TABLE IF NOT EXISTS earnings_cache (
    symbol TEXT NOT NULL,
    filing_key TEXT NOT NULL,
    company_name TEXT,
    filing_datetime TEXT,
    relating_to TEXT,
    revenue REAL,
    revenue_qoq REAL,
    revenue_yoy REAL,
    pat REAL,
    pat_qoq REAL,
    pat_yoy REAL,
    source_note TEXT,
    PRIMARY KEY (symbol, filing_key)
);

CREATE TABLE IF NOT EXISTS trendlyne_snapshot (
    nse_code TEXT PRIMARY KEY,
    stock_name TEXT,
    sector_name TEXT,
    industry_name TEXT,
    current_price REAL,
    market_cap REAL,
    day_change_pct REAL,
    month_change_pct REAL,
    qtr_change_pct REAL,
    yr1_change_pct REAL,
    yr2_change_pct REAL,
    yr3_change_pct REAL,
    yr5_change_pct REAL,
    yr10_change_pct REAL,
    revenue_qtr REAL,
    net_profit_qtr REAL,
    revenue_qoq_growth REAL,
    revenue_yoy_growth REAL,
    net_profit_qoq_growth REAL,
    net_profit_yoy_growth REAL,
    revenue_annual REAL,
    net_profit_annual REAL,
    revenue_annual_yoy_growth REAL,
    net_profit_annual_yoy_growth REAL,
    pe_ttm REAL,
    pe_forward_1y REAL,
    peg_ttm REAL,
    peg_forward_1y REAL,
    pb_adjusted REAL,
    eps_ttm REAL,
    eps_ttm_growth REAL,
    roe_annual REAL,
    roa_annual REAL,
    piotroski_score INTEGER,
    sector_revenue_yoy_growth REAL,
    sector_net_profit_yoy_growth REAL,
    sector_revenue_qoq_growth REAL,
    sector_net_profit_qoq_growth REAL,
    sector_pe_ttm REAL,
    sector_peg_ttm REAL,
    sector_pb_ttm REAL,
    sector_roe REAL,
    sector_roa REAL,
    result_announced_date TEXT,
    latest_result_quarter_end TEXT,
    opm_qtr REAL,
    opm_qtr_year_ago REAL,
    import_date TEXT,
    imported_at TEXT
);
"""


def _ensure_dir():
    os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)


_TURSO_REPLICA_PATH = os.path.join(os.path.dirname(config.DB_PATH), "turso_replica.db")
_turso_conn = None
_turso_lock = threading.Lock()
# Streamlit sessions share the one Turso connection, so they take turns.
_turso_use_lock = threading.RLock()


def _turso_credentials():
    """Prefers Streamlit secrets (works locally via .streamlit/secrets.toml
    and on Streamlit Cloud via the app's Secrets settings, so no token ever
    needs to pass through chat or the repo); falls back to env vars for
    non-Streamlit contexts (scripts, tests). Returns (url, token) or
    (None, None) if not configured -- callers fall back to local SQLite.
    """
    try:
        import streamlit as st
        if "turso_url" in st.secrets and "turso_auth_token" in st.secrets:
            return st.secrets["turso_url"], st.secrets["turso_auth_token"]
    except Exception:
        pass
    url = os.environ.get("TURSO_DATABASE_URL")
    token = os.environ.get("TURSO_AUTH_TOKEN")
    return (url, token) if (url and token) else (None, None)


def _get_turso_conn(url: str, token: str):
    """One connection, reused for the lifetime of the process -- reads are
    then local-file-speed, and only the first call pays for a real sync.
    Writes still go straight to Turso's remote copy every time regardless
    (that's inherent to embedded-replica mode, not something we control
    here), so nothing is lost between this call and the next cold start.
    """
    global _turso_conn
    if _turso_conn is None:
        with _turso_lock:
            if _turso_conn is None:  # re-check: another thread may have won the race
                _ensure_dir()
                conn = libsql.connect(_TURSO_REPLICA_PATH, sync_url=url, auth_token=token)
                conn.sync()
                _turso_conn = conn
    return _turso_conn


@contextmanager
def get_conn():
    url, token = _turso_credentials()
    if url and token and libsql is not None:
        with _turso_use_lock:
            conn = _get_turso_conn(url, token)
            try:
                yield conn  # deliberately not closed, see _get_turso_conn
            except Exception:
                conn.rollback()  # don't leave a half-written batch on a shared connection
                raise
        return
    _ensure_dir()
    conn = sqlite3.connect(config.DB_PATH)
    try:
        yield conn
    finally:
        conn.close()


def storage_backend() -> str:
    """For display only (e.g. the app header) -- lets you confirm which
    backend is actually active after deploying, rather than assuming."""
    url, token = _turso_credentials()
    if url and token and libsql is not None:
        return "Turso (persistent)"
    if url and token and libsql is None:
        return "local SQLite (libsql package missing -- check requirements.txt)"
    return "local SQLite (not persistent on Streamlit Cloud reboots)"


def _migrate(conn):
    """Additive column migrations for DBs created before a schema change.
    Each ALTER is safe to attempt repeatedly -- 'duplicate column' errors
    (already migrated) are the only expected failure and are ignored.
    sqlite3 raises OperationalError for this; libsql (Turso) raises a plain
    ValueError with the same message -- both are caught.
    """
    migrations = [
        "ALTER TABLE index_snapshot ADD COLUMN year_high REAL",
        "ALTER TABLE index_snapshot ADD COLUMN year_low REAL",
        "ALTER TABLE trendlyne_snapshot ADD COLUMN latest_result_quarter_end TEXT",
        "ALTER TABLE trendlyne_snapshot ADD COLUMN opm_qtr REAL",
        "ALTER TABLE trendlyne_snapshot ADD COLUMN opm_qtr_year_ago REAL",
    ]
    for stmt in migrations:
        try:
            conn.execute(stmt)
        except (sqlite3.OperationalError, ValueError):
            pass  # column already exists


def init_db():
    with get_conn() as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
        conn.commit()


_BATCH_ROWS = 200


def _insert_many(conn, table: str, columns: list[str], rows: list, conflict: str = ""):
    """Multi-row INSERTs. With Turso every statement is a round trip over the
    network, so writing tens of thousands of rows one at a time takes far too
    long. libsql also accepts only positional parameters (no :name style).
    `rows` are tuples in `columns` order, or dicts keyed by column.
    """
    one = "(" + ", ".join("?" * len(columns)) + ")"
    for start in range(0, len(rows), _BATCH_ROWS):
        chunk = rows[start:start + _BATCH_ROWS]
        values = []
        for row in chunk:
            for v in ([row[c] for c in columns] if isinstance(row, dict) else row):
                values.append(v.item() if hasattr(v, "item") else v)  # numpy -> Python
        conn.execute(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES "
            f"{', '.join([one] * len(chunk))} {conflict}",
            values,
        )


def _update_on_conflict(keys: list[str], columns: list[str]) -> str:
    updates = ", ".join(f"{c}=excluded.{c}" for c in columns if c not in keys)
    return f"ON CONFLICT({', '.join(keys)}) DO UPDATE SET {updates}"


def get_last_date(series_key: str):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT MAX(date) FROM series_data WHERE series_key = ?", (series_key,)
        ).fetchone()
        return row[0] if row and row[0] else None


def upsert_series(series_key: str, series: pd.Series):
    """series: pandas Series indexed by date-like values, float values."""
    if series is None or len(series) == 0:
        return
    rows = [
        (series_key, pd.Timestamp(idx).strftime("%Y-%m-%d"), float(val))
        for idx, val in series.items()
        if pd.notna(val)
    ]
    if not rows:
        return
    with get_conn() as conn:
        columns = ["series_key", "date", "value"]
        _insert_many(conn, "series_data", columns, rows,
                     _update_on_conflict(["series_key", "date"], columns))
        conn.commit()


def read_series(series_key: str) -> pd.Series:
    with get_conn() as conn:
        df = pd.read_sql_query(
            "SELECT date, value FROM series_data WHERE series_key = ? ORDER BY date",
            conn,
            params=(series_key,),
        )
    if df.empty:
        # A date index even when empty, so callers can filter by date.
        return pd.Series(dtype=float, index=pd.DatetimeIndex([], name="date"), name="value")
    df["date"] = pd.to_datetime(df["date"])
    return df.set_index("date")["value"]


def set_meta(key: str, value: str):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        conn.commit()


def get_meta(key: str, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else default


def touch_last_refresh():
    set_meta("last_refresh", datetime.now().isoformat(timespec="seconds"))


def upsert_news(items: list[dict]):
    if not items:
        return
    columns = ["link", "source", "title", "published", "sentiment_label",
               "sentiment_score", "fetched_at"]
    with get_conn() as conn:
        _insert_many(conn, "news_items", columns, items, "ON CONFLICT(link) DO NOTHING")
        conn.commit()


def read_recent_news(limit: int = 60) -> pd.DataFrame:
    with get_conn() as conn:
        df = pd.read_sql_query(
            "SELECT * FROM news_items ORDER BY published DESC LIMIT ?",
            conn,
            params=(limit,),
        )
    return df


def upsert_index_snapshot(rows: list[dict]):
    if not rows:
        return
    columns = ["nse_name", "last", "pe", "pb", "dy", "change_1d", "change_1w", "change_1m",
               "change_1y", "advances", "declines", "unchanged", "year_high", "year_low", "asof"]
    with get_conn() as conn:
        _insert_many(conn, "index_snapshot", columns, rows,
                     _update_on_conflict(["nse_name"], columns))
        conn.commit()


def replace_index_constituents(index_key: str, symbols: list[str]):
    with get_conn() as conn:
        conn.execute("DELETE FROM index_constituents WHERE index_key = ?", (index_key,))
        _insert_many(conn, "index_constituents", ["index_key", "symbol"],
                     [(index_key, s) for s in symbols])
        conn.commit()


def read_index_constituents(index_key: str) -> list[str]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT symbol FROM index_constituents WHERE index_key = ?", (index_key,)
        ).fetchall()
    return [r[0] for r in rows]


def read_index_snapshot(nse_name: str):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM index_snapshot WHERE nse_name = ?", (nse_name,)
        ).fetchone()
        if not row:
            return None
        cols = [c[0] for c in conn.execute("SELECT * FROM index_snapshot LIMIT 0").description]
        return dict(zip(cols, row))


def upsert_earnings(rows: list[dict]):
    if not rows:
        return
    columns = ["symbol", "filing_key", "company_name", "filing_datetime", "relating_to",
               "revenue", "revenue_qoq", "revenue_yoy", "pat", "pat_qoq", "pat_yoy",
               "source_note"]
    # Name, filing time and quarter stay as first recorded; the figures update.
    updated = ["revenue", "revenue_qoq", "revenue_yoy", "pat", "pat_qoq", "pat_yoy",
               "source_note"]
    with get_conn() as conn:
        _insert_many(conn, "earnings_cache", columns, rows,
                     _update_on_conflict(["symbol", "filing_key"], updated))
        conn.commit()


def read_earnings_since(cutoff_iso: str) -> pd.DataFrame:
    with get_conn() as conn:
        df = pd.read_sql_query(
            "SELECT * FROM earnings_cache WHERE filing_datetime >= ? ORDER BY filing_datetime DESC",
            conn,
            params=(cutoff_iso,),
        )
    return df


TRENDLYNE_COLUMNS = [
    "nse_code", "stock_name", "sector_name", "industry_name", "current_price", "market_cap",
    "day_change_pct", "month_change_pct", "qtr_change_pct", "yr1_change_pct", "yr2_change_pct",
    "yr3_change_pct", "yr5_change_pct", "yr10_change_pct", "revenue_qtr", "net_profit_qtr",
    "revenue_qoq_growth", "revenue_yoy_growth", "net_profit_qoq_growth", "net_profit_yoy_growth",
    "revenue_annual", "net_profit_annual", "revenue_annual_yoy_growth", "net_profit_annual_yoy_growth",
    "pe_ttm", "pe_forward_1y", "peg_ttm", "peg_forward_1y", "pb_adjusted", "eps_ttm",
    "eps_ttm_growth", "roe_annual", "roa_annual", "piotroski_score",
    "sector_revenue_yoy_growth", "sector_net_profit_yoy_growth", "sector_revenue_qoq_growth",
    "sector_net_profit_qoq_growth", "sector_pe_ttm", "sector_peg_ttm", "sector_pb_ttm",
    "sector_roe", "sector_roa",
    "result_announced_date", "latest_result_quarter_end", "opm_qtr", "opm_qtr_year_ago",
    "import_date", "imported_at",
]


def replace_trendlyne_snapshot(rows: list[dict]):
    """Full replace, not an incremental upsert -- each import is a complete
    NIFTY 500 snapshot as of the export date, not a time series to append to.
    """
    if not rows:
        return
    with get_conn() as conn:
        conn.execute("DELETE FROM trendlyne_snapshot")
        _insert_many(conn, "trendlyne_snapshot", TRENDLYNE_COLUMNS, rows)
        conn.commit()


def read_trendlyne_snapshot() -> pd.DataFrame:
    with get_conn() as conn:
        return pd.read_sql_query("SELECT * FROM trendlyne_snapshot", conn)
