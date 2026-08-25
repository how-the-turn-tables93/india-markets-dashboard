"""NIFTY 500 earnings released in the last 48 hours, most recent first."""
import pandas as pd
import streamlit as st

import config
from src import earnings


def render():
    st.caption(
        f"NIFTY 500 companies that filed quarterly results in the last {config.EARNINGS_WINDOW_HOURS} "
        "hours, sorted by filing time (newest first). Revenue/PAT QoQ & YoY are pulled from each "
        "company's screener.in quarterly table (scoped to only same-window reporters, not all 500) "
        "when NSE's own filing doesn't carry comparatives directly."
    )
    df = earnings.get_recent_earnings()
    if df.empty:
        st.info(
            f"No NIFTY 500 companies have filed quarterly results in the last "
            f"{config.EARNINGS_WINDOW_HOURS} hours (or none were detected this refresh — press "
            "Refresh Data to check again)."
        )
        return

    df = df.sort_values("filing_datetime", ascending=False)
    for _, row in df.iterrows():
        filed_at = pd.Timestamp(row["filing_datetime"]).strftime("%d %b, %H:%M")
        with st.container(border=True):
            st.markdown(f"**{row['company_name'] or row['symbol']}** ({row['symbol']})  \n:gray[Filed {filed_at} · {row['relating_to'] or ''}]")
            st.write(earnings.format_summary_line(row))
