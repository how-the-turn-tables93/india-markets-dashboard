"""NIFTY 500 stock screener/leaderboard, built from the Trendlyne import.
Purely a local filter/sort over already-imported data -- no network calls,
so this tab is cheap regardless of how it's used."""
import pandas as pd
import streamlit as st

from src import trendlyne_import

_DISPLAY_COLUMNS = {
    "stock_name": "Stock",
    "nse_code": "NSE Code",
    "sector_name": "Sector",
    "current_price": "Price",
    "market_cap": "Mkt Cap (₹ cr)",
    "day_change_pct": "1D %",
    "yr1_change_pct": "1Yr %",
    "pe_ttm": "PE (TTM)",
    "pe_forward_1y": "PE (Fwd 1Y)",
    "peg_ttm": "PEG (TTM)",
    "pb_adjusted": "P/BV",
    "roe_annual": "ROE %",
    "roa_annual": "ROA %",
    "piotroski_score": "Piotroski",
    "revenue_yoy_growth": "Revenue YoY %",
    "net_profit_yoy_growth": "PAT YoY %",
}


def _upload_widget(has_data: bool):
    """On your own machine, Refresh Data already picks up files from the
    local import folder automatically -- this uploader exists for cloud
    deployments, which can't see your filesystem, but works either way."""
    with st.expander("Upload a Trendlyne export", expanded=not has_data):
        uploaded = st.file_uploader(
            "Trendlyne NIFTY 500 Stock Data Downloader export (.xlsx)", type=["xlsx"]
        )
        if uploaded is not None:
            result = trendlyne_import.import_uploaded(uploaded, uploaded.name)
            if result["imported"]:
                st.success(f"Imported {result['rows']} stocks (dated {result['import_date']}).")
                st.rerun()
            else:
                st.error(f"Import failed: {result['reason']}")


def render():
    df = trendlyne_import.get_snapshot()
    _upload_widget(has_data=not df.empty)

    if df.empty:
        st.info(
            "No Trendlyne import found yet. Export the NIFTY 500 universe from Trendlyne's "
            "Stock Data Downloader, then either save it in the configured local import folder "
            "and press Refresh Data (see README), or upload it directly above."
        )
        return

    import_date = df["import_date"].iloc[0]
    st.caption(
        f"NIFTY 500 universe, as of Trendlyne export dated {import_date}. "
        "This is a manual import (see README) — figures don't update until you re-export "
        "and press Refresh Data, unlike the rest of the dashboard's live sections."
    )

    with st.expander("Filters", expanded=True):
        col1, col2, col3 = st.columns(3)
        sectors = sorted(df["sector_name"].dropna().unique())
        selected_sectors = col1.multiselect("Sector", sectors, default=[])
        min_piotroski = col2.slider("Min Piotroski Score", 0, 9, 0)
        max_pe = col3.number_input("Max PE (TTM), 0 = no limit", min_value=0.0, value=0.0, step=1.0)

        col4, col5 = st.columns(2)
        min_rev_growth = col4.number_input("Min Revenue YoY Growth %", value=-100.0, step=5.0)
        min_profit_growth = col5.number_input("Min PAT YoY Growth %", value=-100.0, step=5.0)

    filtered = df.copy()
    if selected_sectors:
        filtered = filtered[filtered["sector_name"].isin(selected_sectors)]
    filtered = filtered[filtered["piotroski_score"].fillna(0) >= min_piotroski]
    if max_pe > 0:
        filtered = filtered[filtered["pe_ttm"].notna() & (filtered["pe_ttm"] <= max_pe)]
    filtered = filtered[filtered["revenue_yoy_growth"].fillna(-1e9) >= min_rev_growth]
    filtered = filtered[filtered["net_profit_yoy_growth"].fillna(-1e9) >= min_profit_growth]

    st.caption(f"{len(filtered)} of {len(df)} stocks match")

    display_df = filtered[list(_DISPLAY_COLUMNS.keys())].rename(columns=_DISPLAY_COLUMNS)
    display_df = display_df.sort_values("PAT YoY %", ascending=False)
    st.dataframe(display_df, hide_index=True, width="stretch")

    st.caption(
        "PE/PEG/P·BV/ROE/ROA/Piotroski/growth figures are Trendlyne's own computed metrics, "
        "not derived by this dashboard. PEG and forward PE depend on Trendlyne's own growth/"
        "estimate methodology."
    )
