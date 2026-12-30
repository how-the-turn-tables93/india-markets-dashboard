# India Markets & Macro Dashboard

A local Streamlit dashboard for monitoring Indian market indices, valuations,
macro/high-frequency indicators, live news sentiment, and NIFTY 500 earnings
releases — built entirely on free/public data sources.

## Setup

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\streamlit run app.py
```

The app opens in your browser (usually `http://localhost:8501`). On first
run it does a one-time 5-year price backfill for all tracked indices (shows
a progress bar) — subsequent refreshes are incremental and fast.

Optional: set a free [FRED API key](https://fred.stlouisfed.org/docs/api/api_key.html)
as the `FRED_API_KEY` environment variable. Not required — everything works
without it — but is a place to plug in a more official source later if
you extend `src/macro.py`.

### Deploying to Streamlit Community Cloud

Streamlit Cloud does **not** guarantee local files survive an app reboot —
confirmed by [Streamlit's own docs](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data)
and multiple reports of exactly this happening with a local SQLite file. So
the default local-file cache (`data/dashboard.db`) needs a persistent
backend once deployed, or you'll see cached data (Trendlyne import, macro
history, everything) disappear on every reboot.

Fix: [Turso](https://turso.tech) (free tier, SQLite-compatible, no code
changes to any of the SQL in `src/db.py` — only the connection layer
changed). Setup:

1. Sign up at turso.tech, create a database.
2. Get its URL and an auth token (Turso's dashboard "Connect" panel gives
   both, or via their CLI: `turso db show <name> --url` and
   `turso db tokens create <name>`).
3. **Locally**: copy `.streamlit/secrets.toml.example` to
   `.streamlit/secrets.toml` (gitignored — never commit it) and fill in the
   two values.
4. **On Streamlit Cloud**: paste the same two keys into your app's
   Settings → Secrets.

Without these two secrets set, the app falls back to local SQLite
automatically — fine for running on your own machine, not persistent on
Streamlit Cloud. The app header always shows which backend is active
("Storage: Turso (persistent)" vs "Storage: local SQLite (not persistent on
Streamlit Cloud reboots)"), so you can confirm it took effect after
deploying rather than assuming.

How it works: the app always reads a local SQLite file. Every save is also
sent to Turso over its HTTP API (`src/turso.py`), and a fresh container
copies everything back on first use. Every request has a time limit; if
Turso can't be reached the app carries on locally and the header says so
(details in the app logs; reboot to retry).

## How it works

- **Nothing auto-refreshes except News.** Press the **🔄 Refresh Data**
  button (top-right) to pull fresh index prices, valuations, macro readings,
  cockpit indicators, and earnings filings. News refreshes itself every 5
  minutes in the background since you asked for that section to stay closer
  to live.
- Every fetch is **incremental**: a cache (SQLite locally, or Turso when
  configured — see "Deploying to Streamlit Community Cloud" above) tracks
  the last date pulled for each series, so refreshing only requests what's
  new — not a full re-download every time.
- Data sources are unofficial/public endpoints and scrapes, not paid APIs
  (see below) — no data vendor subscription is used or required.

## Data sources by section

| Section | Source | Notes |
|---|---|---|
| Index prices (1D/1W/1M/1Y) | NSE `allIndices` live endpoint | One HTTP call covers all indices at once |
| Index prices (2Y/5Y/custom) | yfinance | Daily closes cached locally |
| PE / P·BV / Div Yield | NSE `allIndices` live endpoint | Current snapshot |
| 5Y median PE | NSE daily index close file (`ind_close_all_*.csv`) | Weekly readings, `src/pe_history.py`; not available for SENSEX |
| Revenue/profit growth, margin change, PEG | NSE constituent lists + Trendlyne manual export | Total-on-total, one-offs excluded — see Trendlyne section below |
| Market breadth (adv/dec) | NSE `allIndices` live endpoint | Per-index, including NIFTY 500 |
| 52-week high/low proximity | NSE `allIndices` live endpoint | `yearHigh`/`yearLow` fields, already fetched — % from high/low added as table columns |
| India VIX / USD-INR / Brent | yfinance | |
| RBI repo rate / 10Y G-Sec yield | tradingeconomics.com (scraped) | |
| FII/DII daily flows | NSE `fiidiiTradeReact` endpoint | |
| Block deals (institutional activity) | NSE `block-deal` endpoint | Today's snapshot only, not a time series. Bulk deals and insider/promoter (PIT) disclosures were also tried but every endpoint/param combination returned empty during testing — omitted, see caveat below |
| GDP, CPI, WPI, IIP, electricity generation, unemployment | MOSPI official API (`src/mospi.py`) | Full history; tradingeconomics is the fallback for the latest reading (except electricity) |
| PMI (mfg & services), bank credit, car sales | tradingeconomics.com (scraped) + `seed/macro_history.csv` | Past values compiled from news reports and RBI/SIAM figures |
| MoM/QoQ and YoY deltas per macro indicator | Derived locally | Shown in small text below each metric — see caveat below |
| Core CPI, Index of Services Production | — | **Not implemented** — no reliable free source found |
| News | RSS: Economic Times Markets, Moneycontrol (x2), Livemint Markets | Business Standard & Reuters India blocked automated RSS access |
| News sentiment | Local VADER + small finance lexicon patch | No external API, no model download |
| Earnings monitor | NSE `corporate-announcements` feed (candidates) + screener.in (confirmation + numbers) | See below |
| Stock screener tab (NIFTY 500) | Trendlyne manual export | PE/PEG/P·BV/ROE/ROA/Piotroski/growth per stock, filterable — see Trendlyne section below |

### Earnings monitor, in detail

NSE's purpose-built "financial results" feed turned out to be **stale** in
testing — it didn't surface same-day filings even with explicit date
ranges. Its general announcements feed *is* live, but doesn't cleanly tag
"quarterly results" vs. other board-meeting outcomes (dividends, buybacks,
etc.). So the pipeline:

1. Pulls NIFTY 500 announcements tagged "Outcome of Board Meeting" /
   "Financial Results" in the last 48 hours (candidates).
2. For each candidate, scrapes screener.in's quarterly Sales/Net Profit
   table and only **confirms** it as a results release if screener's most
   recent quarter column is recent (within ~60 days) — this filters out
   board meetings that weren't actually about quarterly results, and
   supplies the QoQ/YoY figures in the same scrape.
3. Scoped to same-window candidates only (never all 500), to keep scraping
   light.

This means a candidate can legitimately show zero confirmed results if
screener hasn't ingested that quarter yet, or the board meeting wasn't
actually a results filing — this is expected, not a bug.

### Known limitations

- **Every scraped source is unofficial** (NSE's JSON endpoints aren't a
  published public API, and tradingeconomics/screener.in scraping depends on
  page structure). Each fetcher fails independently and shows "unavailable"
  for that one card/row rather than crashing the app — but scrapers may need
  occasional repair if a site changes its markup.
- **Index growth is not free-float weighted**: it sums the full revenue and
  profit of every constituent. See the Trendlyne section below.
- **Seeded macro history is second-hand.** PMI, bank credit and car sales
  have no free history feed, so `seed/macro_history.csv` holds values taken
  mostly from news coverage, with the source noted per row. Months without a
  reliable figure are left as gaps (bank credit December 2025 to June 2026 in
  particular). Car sales figures differ between outlets depending on which
  manufacturers are counted. Check anything you plan to quote.
- **Some sectoral indices aren't available**: Nifty Private Bank, Healthcare,
  Oil & Gas, and Consumer Durables don't resolve on yfinance and are
  omitted rather than shown broken.
- **Core CPI and Index of Services Production** have no free source found
  and are marked unavailable.
- **MoM/QoQ and YoY deltas** show "n/a" where the comparison period is
  missing. For %/index-unit indicators they are plain point differences
  (e.g. "+0.45pp"), not a % change of a %.
- **Block deals only, not bulk deals or insider trading.** NSE's
  `historical/bulk-deals` and `corporates-pit` (insider/promoter, SAST)
  endpoints were tested with several date-range and parameter-name variants
  and consistently returned zero rows — likely deprecated, paginated
  differently, or gated behind params not visible outside NSE's own
  frontend JS. Rather than ship a section that always looks empty, only
  block deals (verified working with live data) are included.

## Trendlyne StratQ (manual import)

Trendlyne's StratQ plan (unlimited downloads, Excel Connect, screener
alerts/backtests) does **not** include a public API — programmatic access is
enterprise-only. So this is a **file-drop workflow**, not automatic:

1. In Trendlyne, export the NIFTY 500 universe via **Stock Data Downloader**
   (the same export used to build this integration) as an `.xlsx`.
2. Save it into `C:\Users\aksha\OneDrive\Documents\Work\Research\NIFTY 500`
   (configurable via `TRENDLYNE_IMPORT_DIR` in `config.py`), with a filename
   containing `nifty-500` (matches `TRENDLYNE_FILE_GLOB`).
3. Press **Refresh Data** — the newest matching file is picked up
   automatically. If the file is unchanged since the last refresh (same
   path + modified time), it's skipped rather than re-parsed.

This feeds two features:
- **Screener tab**: a filterable NIFTY 500 table (sector, PE, forward PE,
  PEG, P/BV, ROE, ROA, Piotroski Score, revenue/PAT growth). Entirely a
  local filter over the imported data — no network calls, so it's free to
  use regardless of refresh frequency.
- **Indices tab** (takeaways, valuation-against-growth chart, scorecard):
  - *Growth* is total-on-total: constituents' latest quarterly revenue or
    profit, summed, against the same companies a year earlier. The export has
    no year-ago rupee columns, so these are worked back from Trendlyne's
    growth percentages (measured against the size of last year's figure).
  - *One-offs* are left out of profit growth when the gap between net margin
    and operating margin moved by more than `ONE_OFF_MARGIN_POINTS` and was
    ordinary in one of the two quarters. The tab lists every company excluded.
    It is a screen, not an accounting review.
  - *Operating margin change* is revenue-weighted and excludes lenders.
  - *Cheap / overheated* is today's PE below the 25th or above the 75th
    percentile of its own weekly readings over 5 years (`config.py`).
  - Needs the export columns `Operating Profit Margin Qtr %` and
    `Operating Profit Margin Qtr 4Qtr ago %` for margins and one-offs.
  - SENSEX has no constituent list or PE history, so it only appears in the
    detailed table.

This data is only as fresh as your last Trendlyne export — unlike the rest
of the dashboard, it does not update on its own between exports.

Not yet built from the original StratQ proposal: using "Result Announced
Date" + the file's pre-computed growth figures to replace the
screener.in-scrape-based earnings pipeline. A natural next step if useful.

## Project layout

```
app.py              Streamlit entrypoint (top bar, refresh button, tabs)
config.py            Index universe, macro indicator registry, news feeds
src/db.py             Cache layer (incremental series storage; SQLite or Turso)
src/indices.py         yfinance price history + returns
src/fundamentals.py     NSE live snapshot (PE/P-BV/div yield/breadth)
src/cockpit.py           India VIX, USD/INR, Brent, G-Sec, repo rate, FII/DII
src/institutional.py      Block deals (institutional activity)
src/macro.py              Macro history, seed loading and tradingeconomics scrapers
src/mospi.py               MOSPI official series
src/pe_history.py            5-year weekly index PE history
src/news.py                RSS pull + storage
src/sentiment.py            Local VADER sentiment scoring
src/earnings.py              NIFTY 500 earnings candidate detection + screener confirmation
src/trendlyne_import.py       Manual Trendlyne export ingestion (screener + growth weighting)
src/index_constituents.py      NSE constituent list fetcher (one file per index)
src/index_growth.py             Index revenue/profit growth, margins, one-off screen
ui/*.py                          One render() function per tab (incl. screener_tab.py)
```

## Opinion: what I'd add or drop

**Add:**
- *Sector rotation view* — 1M/3M relative return of each sectoral index vs.
  NIFTY 50, since that's usually more actionable than absolute sector
  returns for a monitoring dashboard.
- *Options-implied signals* — NIFTY PCR (put-call ratio) and max pain,
  alongside India VIX, since they're free (NSE option-chain endpoint) and
  commonly used short-term sentiment gauges.
- *Alerts/thresholds* — e.g. flag when a macro reading moves outside its
  own trailing range, once enough local history has accumulated to make
  that meaningful (won't be useful in month one).

**Consider dropping / de-emphasizing:**
- *Index PEG*: a cap-weighted average of company PEGs, which negative
  values can distort. Consider dropping it from the detailed table.

I did **not** implement Core CPI or Index of Services Production (no
reliable free source found in testing) — flagging rather than silently
dropping, since you explicitly asked for them.
