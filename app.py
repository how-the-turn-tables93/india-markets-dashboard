"""India Macro & Markets Monitoring Dashboard -- entrypoint.

Everything except the News tab is refreshed only on demand (the top-right
button) to keep network/compute usage contained; News refreshes on its own
short timer. See README.md for setup, data sources, and known limitations.
"""
import pandas as pd
import streamlit as st

import config
from src import (
    cockpit, db, earnings, fundamentals, index_constituents, indices, institutional, macro,
    pe_history, trendlyne_import,
)
from ui import earnings_tab, indices_tab, macro_tab, news_tab, screener_tab

st.set_page_config(page_title="India Markets & Macro Dashboard", layout="wide")
db.init_db()
macro.load_seed()


def run_full_refresh():
    progress = st.progress(0.0, text="Refreshing index prices…")
    indices.refresh_all_indices(config.ALL_INDICES)
    progress.progress(0.35, text="Refreshing index valuation snapshot…")
    fundamentals.refresh_fundamentals_snapshot(config.ALL_INDICES)
    progress.progress(0.45, text="Refreshing 5-year PE history (the first run takes longer)…")
    pe_history.refresh(config.ALL_INDICES)
    progress.progress(0.5, text="Refreshing market cockpit…")
    cockpit.refresh_yf_cockpit()
    cockpit.refresh_repo_rate()
    cockpit.refresh_gsec_10y()
    cockpit.refresh_fii_dii()
    institutional.refresh_block_deals()
    progress.progress(0.7, text="Refreshing macro indicators…")
    macro.refresh_all_indicators()
    progress.progress(0.9, text="Refreshing earnings monitor…")
    earnings.refresh_earnings()
    progress.progress(0.95, text="Checking for a new Trendlyne export…")
    trendlyne_import.import_latest()
    progress.progress(0.98, text="Refreshing index constituent lists…")
    index_constituents.refresh_all()
    progress.progress(1.0, text="Done")
    db.touch_last_refresh()
    progress.empty()


header_left, header_right = st.columns([4, 1])
with header_left:
    st.title("🇮🇳 India Markets & Macro Dashboard")
    last_refresh = db.get_meta("last_refresh")
    if last_refresh:
        ts = pd.Timestamp(last_refresh).strftime("%d %b %Y, %H:%M:%S")
        st.caption(f"Last refreshed: {ts} (local) · Storage: {db.storage_backend()}")
    else:
        st.caption(
            "Not yet refreshed — press Refresh Data to pull live data for the first time. "
            f"· Storage: {db.storage_backend()}"
        )
with header_right:
    st.write("")
    if st.button("🔄 Refresh Data", width="stretch", type="primary"):
        with st.spinner("Refreshing…"):
            run_full_refresh()
        st.rerun()

tab_indices, tab_macro, tab_screener, tab_news, tab_earnings = st.tabs(
    ["📈 Indices", "🌐 Macro & Cockpit", "🔍 Screener", "📰 News", "📢 Earnings"]
)

with tab_indices:
    indices_tab.render()

with tab_macro:
    macro_tab.render()

with tab_screener:
    screener_tab.render()

with tab_news:
    news_tab.render()

with tab_earnings:
    earnings_tab.render()
