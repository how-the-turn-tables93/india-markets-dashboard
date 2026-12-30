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

How it works: Turso's "embedded replica" mode keeps a fast local read
replica file, while every write goes straight to Turso's remote copy. A
fresh container just re-syncs that replica from Turso on its next cold
start instead of starting from an empty database.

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
| Revenue/PAT Growth (YoY) + PEG, all indices | NSE constituent lists + Trendlyne manual export | Real, constituent-weighted — see Trendlyne section below |
| Market breadth (adv/dec) | NSE `allIndices` live endpoint | Per-index, including NIFTY 500 |
| 52-week high/low proximity | NSE `allIndices` live endpoint | `yearHigh`/`yearLow` fields, already fetched — % from high/low added as table columns |
| India VIX / USD-INR / Brent | yfinance | |
| RBI repo rate / 10Y G-Sec yield | tradingeconomics.com (scraped) | |
| FII/DII daily flows | NSE `fiidiiTradeReact` endpoint | |
| Block deals (institutional activity) | NSE `block-deal` endpoint | Today's snapshot only, not a time series. Bulk deals and insider/promoter (PIT) disclosures were also tried but every endpoint/param combination returned empty during testing — omitted, see caveat below |
| GDP, CPI, WPI, IIP, PMI (mfg & services), electricity, credit growth, car sales, unemployment | tradingeconomics.com (scraped) | See caveat below |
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
- **Revenue/PAT Growth and PEG are weighted by *total* market cap, not
  *free-float* market cap** (which is what NSE's indices actually use, but
  isn't published free in bulk anywhere) — see the Trendlyne section below
  for the full methodology and its "(approx.)" fallback for SENSEX.
- **Macro indicator history also builds up locally** for the same reason —
  tradingeconomics' free pages only expose the latest reading (parsed from
  page text), not a bulk historical series. Each refresh appends one new
  dated point.
- **GDP and Unemployment (PLFS)** are inherently quarterly, not
  high-frequency, despite being grouped in that section.
- **Some sectoral indices aren't available**: Nifty Private Bank, Healthcare,
  Oil & Gas, and Consumer Durables don't resolve on yfinance and are
  omitted rather than shown broken.
- **Core CPI and Index of Services Production** have no free source found
  and are marked unavailable — a MOSPI-specific scraper would be needed to
  add them.
- **MoM/QoQ and YoY deltas** on each macro card come from the app's own
  accumulated local history, with one shortcut: several tradingeconomics
  pages state *both* the latest and the immediately-preceding reading in the
  same sentence (e.g. CPI, PMI, electricity, car sales), so MoM/QoQ for
  those is available from the very first refresh. Indicators whose page only
  states the latest YoY figure (GDP, WPI, IIP, credit growth, unemployment)
  show "n/a" for MoM/QoQ until the app has captured two separate periods
  itself. For %/index-unit indicators, deltas are shown as a plain
  percentage-point/index-point difference (e.g. "+0.45pp"), not a relative
  % change of a %, since the latter reads as confusing ("inflation fell 11%
  MoM" when it actually just eased slightly).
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
- **Revenue/PAT Growth (YoY) + PEG for every index** (Indices tab, both
  broad and sectoral): a real, **constituent-weighted** figure, not an
  approximation or a sector-taxonomy proxy. For each index:
  1. Its official constituent list is pulled from NSE's free archive CSVs
     (`src/index_constituents.py`, one file per index, re-fetched at most
     once/day since these change rarely).
  2. Each constituent's revenue/PAT YoY growth and market cap come from your
     Trendlyne import.
  3. The index-level figure is the **market-cap-weighted average** across
     matched constituents: `Σ(cap_i × growth_i) / Σ(cap_i)`.

  **Weighting caveat**: NSE's indices are *free-float* market-cap weighted,
  but free-float weights aren't published free in bulk anywhere, so *total*
  market cap (what Trendlyne's export gives) is used as the weighting proxy
  instead. This over-weights companies with large promoter/government
  holdings relative to their true index weight — most visible for PSU
  banks. Directionally right, not exact.

  Each index's table row shows a **"Constituent Coverage"** figure (e.g.
  "14/14") — how many of the index's official constituents were actually
  found in your Trendlyne import. Usually complete; a gap just means a
  smaller/newer listing isn't in that particular export.

  It also shows **"Reported Latest Qtr"** (e.g. "31/50") — of the matched
  constituents, how many have actually reported the most recently completed
  calendar quarter (Trendlyne's `Latest financial result` date), vs. still
  showing an older quarter's figures. Since the growth blend above mixes
  whatever quarter each constituent last reported, this tells you how
  "current" that blend really is: a low count right after quarter-end is
  normal (most companies haven't reported yet), but a persistently low count
  well into the reporting season means the index figure is still mostly
  last quarter's data.

  **SENSEX is the one exception** — it's a BSE index and no free BSE
  constituent list was found, so it still falls back to the older, cruder
  Price÷PE-derived approximation (labeled "(approx.)"). That same fallback
  applies to every index if you haven't imported a Trendlyne file at all.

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
src/fundamentals.py     NSE live snapshot (PE/P-BV/div yield/breadth) + approx growth/PEG fallback
src/cockpit.py           India VIX, USD/INR, Brent, G-Sec, repo rate, FII/DII
src/institutional.py      Block deals (institutional activity)
src/macro.py              Macro indicator scrapers (tradingeconomics)
src/news.py                RSS pull + storage
src/sentiment.py            Local VADER sentiment scoring
src/earnings.py              NIFTY 500 earnings candidate detection + screener confirmation
src/trendlyne_import.py       Manual Trendlyne export ingestion (screener + growth weighting)
src/index_constituents.py      NSE constituent list fetcher (one file per index)
src/index_growth.py             Constituent-weighted Revenue/PAT growth + PEG per index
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
- *SENSEX's "(approx.)" PEG fallback*: now that every NSE index gets a real,
  constituent-weighted figure, SENSEX's cruder Price÷PE-derived number is
  the one holdout that could be misread as comparable. Worth either finding
  a free BSE constituent source to bring it in line, or marking it more
  prominently as not-comparable to the rest of the table.
- *Unemployment rate* in the "high-frequency" section — PLFS is quarterly
  and lags; it might read better moved into a lower-frequency "structural"
  sub-section rather than sitting alongside monthly PMI/IIP.

I did **not** implement Core CPI or Index of Services Production (no
reliable free source found in testing) — flagging rather than silently
dropping, since you explicitly asked for them.
