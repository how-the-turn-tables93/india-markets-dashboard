"""Central registry of everything the dashboard fetches: index universe, macro
indicators, cockpit series, and news feeds. Kept as plain data so new entries
can be added without touching fetch/UI logic.
"""
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "dashboard.db")

# Optional: set a free FRED API key (https://fred.stlouisfed.org/docs/api/api_key.html)
# as an environment variable to enable FRED as a source for some macro series.
# Everything works without it (falls back to scraped sources) but FRED is more
# reliable where available.
FRED_API_KEY = os.environ.get("FRED_API_KEY", "")

# ---------------------------------------------------------------------------
# Index universe. Tickers verified live against yfinance. Some commonly-named
# sectoral indices (Nifty Private Bank, Healthcare, Oil & Gas, Consumer
# Durables) don't resolve on yfinance and are intentionally omitted rather
# than silently shown broken -- see README "Known limitations".
# ---------------------------------------------------------------------------
BROAD_INDICES = [
    {"key": "NIFTY 50", "ticker": "^NSEI", "nse_name": "NIFTY 50"},
    {"key": "NIFTY NEXT 50", "ticker": "^NSMIDCP", "nse_name": "NIFTY NEXT 50"},
    {"key": "NIFTY 100", "ticker": "^CNX100", "nse_name": "NIFTY 100"},
    {"key": "NIFTY 200", "ticker": "^CNX200", "nse_name": "NIFTY 200"},
    {"key": "NIFTY 500", "ticker": "^CRSLDX", "nse_name": "NIFTY 500"},
    {"key": "NIFTY MIDCAP 150", "ticker": "NIFTYMIDCAP150.NS", "nse_name": "NIFTY MIDCAP 150"},
    {"key": "NIFTY SMALLCAP 250", "ticker": "NIFTYSMLCAP250.NS", "nse_name": "NIFTY SMALLCAP 250"},
    {"key": "SENSEX", "ticker": "^BSESN", "nse_name": None},
]

SECTORAL_INDICES = [
    {"key": "NIFTY BANK", "ticker": "^NSEBANK", "nse_name": "NIFTY BANK"},
    {"key": "NIFTY IT", "ticker": "^CNXIT", "nse_name": "NIFTY IT"},
    {"key": "NIFTY AUTO", "ticker": "^CNXAUTO", "nse_name": "NIFTY AUTO"},
    {"key": "NIFTY FMCG", "ticker": "^CNXFMCG", "nse_name": "NIFTY FMCG"},
    {"key": "NIFTY PHARMA", "ticker": "^CNXPHARMA", "nse_name": "NIFTY PHARMA"},
    {"key": "NIFTY METAL", "ticker": "^CNXMETAL", "nse_name": "NIFTY METAL"},
    {"key": "NIFTY ENERGY", "ticker": "^CNXENERGY", "nse_name": "NIFTY ENERGY"},
    {"key": "NIFTY REALTY", "ticker": "^CNXREALTY", "nse_name": "NIFTY REALTY"},
    {"key": "NIFTY MEDIA", "ticker": "^CNXMEDIA", "nse_name": "NIFTY MEDIA"},
    {"key": "NIFTY PSU BANK", "ticker": "^CNXPSUBANK", "nse_name": "NIFTY PSU BANK"},
    {"key": "NIFTY FINANCIAL SERVICES", "ticker": "NIFTY_FIN_SERVICE.NS", "nse_name": "NIFTY FINANCIAL SERVICES"},
    {"key": "NIFTY INFRA", "ticker": "^CNXINFRA", "nse_name": "NIFTY INFRASTRUCTURE"},
]

ALL_INDICES = BROAD_INDICES + SECTORAL_INDICES

RETURN_PERIODS = ["1D", "1W", "1M", "1Y", "2Y", "5Y"]

# ---------------------------------------------------------------------------
# Cockpit strip: single-value / short high-frequency market signals.
# ---------------------------------------------------------------------------
COCKPIT_YF_TICKERS = {
    "India VIX": "^INDIAVIX",
    "USD/INR": "INR=X",
    "Brent Crude ($/bbl)": "BZ=F",
}

# ---------------------------------------------------------------------------
# Macro & high-frequency indicator registry. Each entry names a fetcher
# function (in src/macro.py) that returns a tidy pandas Series indexed by
# date. `frequency` is shown in the UI so users don't mistake a quarterly
# series for something that updates daily.
# ---------------------------------------------------------------------------
MACRO_INDICATORS = [
    {"key": "gdp_growth", "label": "Real GDP Growth (YoY)", "frequency": "Quarterly", "unit": "%"},
    {"key": "cpi_inflation", "label": "CPI Inflation (YoY)", "frequency": "Monthly", "unit": "%"},
    {"key": "core_cpi_inflation", "label": "Core CPI Inflation (YoY)", "frequency": "Monthly", "unit": "%"},
    {"key": "wpi_inflation", "label": "WPI Inflation (YoY)", "frequency": "Monthly", "unit": "%"},
    {"key": "iip_growth", "label": "IIP Growth (YoY)", "frequency": "Monthly", "unit": "%"},
    {"key": "isp_growth", "label": "Index of Services Production Growth (YoY)", "frequency": "Quarterly", "unit": "%"},
    {"key": "pmi_manufacturing", "label": "Manufacturing PMI", "frequency": "Monthly", "unit": "index"},
    {"key": "pmi_services", "label": "Services PMI", "frequency": "Monthly", "unit": "index"},
    {"key": "electricity_growth", "label": "Electricity Generation Growth (YoY)", "frequency": "Monthly", "unit": "%"},
    {"key": "credit_growth", "label": "Bank Credit Growth (YoY)", "frequency": "Monthly", "unit": "%"},
    {"key": "car_sales_growth", "label": "Passenger Vehicle Registrations", "frequency": "Monthly", "unit": "units", "is_level": True},
    {"key": "unemployment_rate", "label": "Unemployment Rate (PLFS)", "frequency": "Monthly", "unit": "%"},
]

# ---------------------------------------------------------------------------
# News RSS feeds. Verified live at build time -- Business Standard and Reuters
# India blocked automated/RSS requests (403/401) and were dropped.
# ---------------------------------------------------------------------------
NEWS_FEEDS = {
    "Economic Times Markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "Moneycontrol Business": "https://www.moneycontrol.com/rss/business.xml",
    "Moneycontrol Markets": "https://www.moneycontrol.com/rss/marketreports.xml",
    "Livemint Markets": "https://www.livemint.com/rss/markets",
}

NEWS_AUTOREFRESH_MS = 5 * 60 * 1000  # 5 minutes

# ---------------------------------------------------------------------------
# Earnings monitor
# ---------------------------------------------------------------------------
NIFTY500_CONSTITUENTS_URL = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
EARNINGS_WINDOW_HOURS = 48

# Index screening rules (Indices tab).
CHEAP_PE_PERCENTILE = 25        # today's PE below this share of its 5Y weekly readings
OVERHEATED_PE_PERCENTILE = 75
STRONG_GROWTH_PCT = 15
# A company is treated as having a one-off when the gap between its net margin
# and operating margin moved by more than this many points year on year.
ONE_OFF_MARGIN_POINTS = 25

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# ---------------------------------------------------------------------------
# Trendlyne NIFTY 500 "Stock Data Downloader" export (manual import).
# There's no API on the StratQ plan. Two ways in:
#   - Local folder scan: drop the file in TRENDLYNE_IMPORT_DIR, and it's
#     picked up on the next Refresh Data click (newest file matching the
#     pattern wins). Only works where the app can see your filesystem --
#     override via the TRENDLYNE_IMPORT_DIR env var for your own machine/
#     path; the default below is a placeholder that resolves to nothing on
#     a cloud host, which is fine.
#   - Upload widget (Screener tab): works anywhere, including cloud
#     deployments with no filesystem access.
# Neither is required for the app to run; sections that use this data just
# show "no import found" until one succeeds.
# ---------------------------------------------------------------------------
TRENDLYNE_IMPORT_DIR = os.environ.get(
    "TRENDLYNE_IMPORT_DIR", os.path.join(os.path.dirname(__file__), "data", "trendlyne_imports")
)
TRENDLYNE_FILE_GLOB = "*nifty-500*.xlsx"

# ---------------------------------------------------------------------------
# Index constituent lists (NSE's free archive CSVs -- Symbol/Company/
# Industry/ISIN, no weights). Used with Trendlyne's per-stock market cap as
# a weighting proxy to compute real constituent-weighted revenue/PAT growth
# per index -- see src/index_growth.py. Verified live for every index we
# track except SENSEX (a BSE index; no free NSE constituent file exists for
# it, so it keeps the price/PE-derived approximation only).
# ---------------------------------------------------------------------------
INDEX_CONSTITUENT_FILES = {
    "NIFTY 50": "ind_nifty50list.csv",
    "NIFTY NEXT 50": "ind_niftynext50list.csv",
    "NIFTY 100": "ind_nifty100list.csv",
    "NIFTY 200": "ind_nifty200list.csv",
    "NIFTY 500": "ind_nifty500list.csv",
    "NIFTY MIDCAP 150": "ind_niftymidcap150list.csv",
    "NIFTY SMALLCAP 250": "ind_niftysmallcap250list.csv",
    "NIFTY BANK": "ind_niftybanklist.csv",
    "NIFTY IT": "ind_niftyitlist.csv",
    "NIFTY AUTO": "ind_niftyautolist.csv",
    "NIFTY FMCG": "ind_niftyfmcglist.csv",
    "NIFTY PHARMA": "ind_niftypharmalist.csv",
    "NIFTY METAL": "ind_niftymetallist.csv",
    "NIFTY ENERGY": "ind_niftyenergylist.csv",
    "NIFTY REALTY": "ind_niftyrealtylist.csv",
    "NIFTY MEDIA": "ind_niftymedialist.csv",
    "NIFTY PSU BANK": "ind_niftypsubanklist.csv",
    "NIFTY FINANCIAL SERVICES": "ind_niftyfinancelist.csv",
    "NIFTY INFRA": "ind_niftyinfralist.csv",
}
INDEX_CONSTITUENTS_BASE_URL = "https://archives.nseindia.com/content/indices/"
