"""Manual import of Trendlyne's NIFTY 500 "Stock Data Downloader" export.

There's no API on Trendlyne's StratQ plan (see README), so this is a manual
file-drop, in two flavours:
  - Local folder scan (import_latest): export from Trendlyne, save it into
    config.TRENDLYNE_IMPORT_DIR, and the newest matching file is picked up
    automatically on the next Refresh Data click. Only works when the app
    can see your local filesystem.
  - File upload (import_uploaded): the cloud-deployment equivalent -- a
    hosted app has no access to your machine, so the Screener tab offers an
    upload widget instead. Same parsing, same result.
Both are entirely optional -- sections that use this data just show "no
import found" until one succeeds.

The export re-uses a handful of reference columns (Current Price, Market
Cap, sector/industry name, Result Announced Date) at multiple points in the
sheet, which pandas reads back as suffixed duplicates ('Current Price',
'Current Price.1', ...). Only the first occurrence of each is used.
"""
import glob
import os
import re
import shutil
import tempfile
from datetime import datetime

import pandas as pd

import config
from src import db

# Trendlyne header -> our internal column name. Only the first occurrence of
# a repeated header (pandas suffixes duplicates as .1, .2, ...) is used.
_COLUMN_MAP = {
    "Stock Name": "stock_name",
    "NSE Code": "nse_code",
    "sector_name": "sector_name",
    "Industry Name": "industry_name",
    "Current Price": "current_price",
    "Market Capitalization": "market_cap",
    "Operating Revenue Qtr": "revenue_qtr",
    "Net Profit Qtr": "net_profit_qtr",
    "Revenue QoQ Growth %": "revenue_qoq_growth",
    "Revenue Growth Qtr YoY %": "revenue_yoy_growth",
    "Net Profit Qtr Growth YoY %": "net_profit_yoy_growth",
    "Net Profit QoQ Growth %": "net_profit_qoq_growth",
    "Sector Revenue Growth Qtr YoY %": "sector_revenue_yoy_growth",
    "Sector Net Profit Growth Qtr YoY %": "sector_net_profit_yoy_growth",
    "Sector Revenue Growth Qtr QoQ %": "sector_revenue_qoq_growth",
    "Sector Net Profit Growth Qtr QoQ %": "sector_net_profit_qoq_growth",
    "Operating Revenue Annual": "revenue_annual",
    "Net Profit Annual": "net_profit_annual",
    "Revenue Growth Annual YoY %": "revenue_annual_yoy_growth",
    "Net Profit Annual YoY Growth %": "net_profit_annual_yoy_growth",
    "Result Announced Date": "result_announced_date",
    "Latest financial result": "latest_result_quarter_end",
    "Day change %": "day_change_pct",
    "Month Change %": "month_change_pct",
    "Qtr Change %": "qtr_change_pct",
    "1Yr change %": "yr1_change_pct",
    "2Yr price change %": "yr2_change_pct",
    "3Yr price change %": "yr3_change_pct",
    "5Yr price change %": "yr5_change_pct",
    "10Yr price change %": "yr10_change_pct",
    "PE TTM Price to Earnings": "pe_ttm",
    "Forecaster Estimates 1Y forward PE": "pe_forward_1y",
    "PEG TTM PE to Growth": "peg_ttm",
    "Forecaster Estimates 1Y forward PEG": "peg_forward_1y",
    "Sector PE TTM": "sector_pe_ttm",
    "Sector PEG TTM": "sector_peg_ttm",
    "Sector Price to Book TTM": "sector_pb_ttm",
    "Price to Book Value Adjusted": "pb_adjusted",
    "Basic EPS TTM": "eps_ttm",
    "EPS TTM Growth %": "eps_ttm_growth",
    "ROE Annual %": "roe_annual",
    "Sector Return on Equity ROE": "sector_roe",
    "RoA Annual %": "roa_annual",
    "Sector Return on Assets": "sector_roa",
    "Piotroski Score": "piotroski_score",
    "Operating Profit Margin Qtr %": "opm_qtr",
    "Operating Profit Margin Qtr 4Qtr ago %": "opm_qtr_year_ago",
}
# Bump when _COLUMN_MAP gains columns, so an unchanged file is read again.
_PARSE_VERSION = "2"

_LAST_IMPORT_PATH_KEY = "trendlyne_last_import_path"
_LAST_IMPORT_MTIME_KEY = "trendlyne_last_import_mtime"


def find_latest_export():
    pattern = os.path.join(config.TRENDLYNE_IMPORT_DIR, config.TRENDLYNE_FILE_GLOB)
    matches = glob.glob(pattern)
    if not matches:
        return None
    return max(matches, key=os.path.getmtime)


def _read_excel_robust(path: str) -> pd.DataFrame:
    """OneDrive can hold a lock or leave a file as a cloud-only placeholder,
    which raises PermissionError on a direct read -- copying to a temp path
    first works around both.
    """
    try:
        return pd.read_excel(path, sheet_name=0)
    except PermissionError:
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp_path = tmp.name
        try:
            shutil.copy2(path, tmp_path)
            return pd.read_excel(tmp_path, sheet_name=0)
        finally:
            os.unlink(tmp_path)


def _first_occurrence_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Keep only the first column for any header that pandas suffixed as a
    duplicate (Trendlyne repeats a few reference columns in the sheet)."""
    seen = set()
    keep = []
    for col in df.columns:
        base = col.rsplit(".", 1)[0] if col not in _COLUMN_MAP and "." in col else col
        if base in _COLUMN_MAP and base not in seen:
            seen.add(base)
            keep.append(col)
    renamed = df[keep].copy()
    renamed.columns = [
        _COLUMN_MAP[c.rsplit(".", 1)[0] if c not in _COLUMN_MAP else c] for c in keep
    ]
    return renamed


def _ingest_dataframe(raw: pd.DataFrame, import_date: str, source_label: str):
    """Shared parse+store logic for both the local-folder and upload paths."""
    df = _first_occurrence_columns(raw)
    if "nse_code" not in df.columns or df.empty:
        return {"imported": False, "reason": "unexpected_format"}

    now_iso = datetime.now().isoformat(timespec="seconds")
    if "result_announced_date" in df.columns:
        df["result_announced_date"] = pd.to_datetime(
            df["result_announced_date"], errors="coerce"
        ).dt.date.astype(str)
    if "latest_result_quarter_end" in df.columns:
        df["latest_result_quarter_end"] = pd.to_datetime(
            df["latest_result_quarter_end"], errors="coerce"
        ).dt.date.astype(str)

    rows = []
    for _, row in df.iterrows():
        record = {col: row.get(col) for col in db.TRENDLYNE_COLUMNS}
        record["import_date"] = import_date
        record["imported_at"] = now_iso
        for key, val in record.items():
            if pd.isna(val):
                record[key] = None
        rows.append(record)

    db.replace_trendlyne_snapshot(rows)
    return {"imported": True, "source": source_label, "rows": len(rows), "import_date": import_date}


def import_latest():
    """Finds, parses, and stores the latest Trendlyne export from the local
    folder (config.TRENDLYNE_IMPORT_DIR). Returns {'imported': True,
    'path': ..., 'rows': N, 'import_date': ...} on success, {'imported':
    False, 'reason': ...} otherwise. Skips re-parsing (returns
    imported=False, reason='unchanged') if the same file (by path + mtime)
    was already imported. No-ops harmlessly if the folder doesn't exist or
    is empty -- e.g. on a cloud deployment with no access to it (use
    import_uploaded there instead).
    """
    path = find_latest_export()
    if not path:
        return {"imported": False, "reason": "no_file_found"}

    mtime = f"{os.path.getmtime(path)}|{_PARSE_VERSION}"
    if (db.get_meta(_LAST_IMPORT_PATH_KEY) == path
            and db.get_meta(_LAST_IMPORT_MTIME_KEY) == mtime):
        return {"imported": False, "reason": "unchanged"}

    try:
        raw = _read_excel_robust(path)
    except Exception as e:
        return {"imported": False, "reason": f"read_error: {e}"}

    import_date = datetime.fromtimestamp(os.path.getmtime(path)).date().isoformat()
    result = _ingest_dataframe(raw, import_date, path)
    if result["imported"]:
        db.set_meta(_LAST_IMPORT_PATH_KEY, path)
        db.set_meta(_LAST_IMPORT_MTIME_KEY, mtime)
        result["path"] = path
    return result


def import_uploaded(file_obj, filename: str = ""):
    """Ingests a file uploaded through the UI (e.g. Streamlit's
    st.file_uploader) -- the cloud-deployment alternative to import_latest,
    since a hosted app can't see your machine's filesystem. `file_obj` is
    anything pandas.read_excel accepts (a file-like object or bytes).
    """
    try:
        raw = pd.read_excel(file_obj, sheet_name=0)
    except Exception as e:
        return {"imported": False, "reason": f"read_error: {e}"}

    date_match = re.match(r"(\d{4}-\d{2}-\d{2})", filename or "")
    import_date = date_match.group(1) if date_match else datetime.now().date().isoformat()

    result = _ingest_dataframe(raw, import_date, filename or "uploaded file")
    if result["imported"]:
        db.set_meta(_LAST_IMPORT_PATH_KEY, f"upload:{filename}")
        db.set_meta(_LAST_IMPORT_MTIME_KEY, datetime.now().isoformat())
    return result


def get_snapshot() -> pd.DataFrame:
    return db.read_trendlyne_snapshot()


def get_import_date():
    df = get_snapshot()
    if df.empty:
        return None
    return df["import_date"].iloc[0]


def latest_completed_quarter_end(as_of=None) -> pd.Timestamp:
    """The most recently completed calendar quarter-end (Mar 31 / Jun 30 /
    Sep 30 / Dec 31) on or before `as_of` (defaults to today). This is the
    quarter every constituent is expected to have reported by now -- used
    to measure how many actually have (src/index_growth.py).
    """
    as_of = pd.Timestamp(as_of) if as_of is not None else pd.Timestamp.now()
    quarter_ends = [
        pd.Timestamp(year=as_of.year, month=3, day=31),
        pd.Timestamp(year=as_of.year, month=6, day=30),
        pd.Timestamp(year=as_of.year, month=9, day=30),
        pd.Timestamp(year=as_of.year, month=12, day=31),
    ]
    passed = [q for q in quarter_ends if q <= as_of]
    if passed:
        return max(passed)
    return pd.Timestamp(year=as_of.year - 1, month=12, day=31)
