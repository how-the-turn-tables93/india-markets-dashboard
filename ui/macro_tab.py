"""Macro & high-frequency indicators + market cockpit strip."""
import pandas as pd
import plotly.express as px
import streamlit as st

import config
from src import cockpit, fundamentals, institutional, macro


def _cockpit_strip():
    st.subheader("Market Cockpit")
    cols = st.columns(6)

    yf_vals = {}
    for label, ticker in config.COCKPIT_YF_TICKERS.items():
        series = pd.Series(dtype=float)
        try:
            from src import db
            series = db.read_series(cockpit.YF_SERIES_PREFIX + ticker)
        except Exception:
            pass
        yf_vals[label] = float(series.iloc[-1]) if not series.empty else None

    cols[0].metric("India VIX", f"{yf_vals.get('India VIX'):.2f}" if yf_vals.get("India VIX") else "—")
    cols[1].metric("USD/INR", f"{yf_vals.get('USD/INR'):.2f}" if yf_vals.get("USD/INR") else "—")
    cols[2].metric("Brent Crude", f"${yf_vals.get('Brent Crude ($/bbl)'):.1f}" if yf_vals.get("Brent Crude ($/bbl)") else "—")

    repo = macro.get_history("cockpit_repo_rate")
    gsec = macro.get_history("cockpit_gsec_10y")
    cols[3].metric("RBI Repo Rate", f"{repo.iloc[-1]:.2f}%" if not repo.empty else "—")
    cols[4].metric("10Y G-Sec Yield", f"{gsec.iloc[-1]:.2f}%" if not gsec.empty else "—")

    fii_dii = cockpit.get_last_fii_dii()
    if fii_dii:
        fii_net = fii_dii.get("FII/FPI", {}).get("net")
        dii_net = fii_dii.get("DII", {}).get("net")
        cols[5].metric(
            "FII/DII Net (₹ cr)",
            f"FII {fii_net:+,.0f}" if fii_net is not None else "—",
            delta=f"DII {dii_net:+,.0f}" if dii_net is not None else None,
        )
    else:
        cols[5].metric("FII/DII Net (₹ cr)", "—")

    n500 = fundamentals.get_snapshot("NIFTY 500")
    if n500 and n500.get("advances") is not None:
        st.caption(
            f"NIFTY 500 breadth: {n500['advances']} advances / {n500['declines']} declines / "
            f"{n500['unchanged']} unchanged"
        )


def _indicator_card(indicator):
    key = indicator["key"]
    is_level = indicator.get("is_level", False)
    unit = indicator["unit"]
    prior_label = "QoQ" if indicator["frequency"] == "Quarterly" else "MoM"
    value, period, prior_change, yoy_change = macro.get_period_changes(key, is_level=is_level)
    hist = macro.get_indicator_history(key)

    def _fmt_change(change):
        if change is None:
            return "n/a"
        if is_level:
            return f"{change:+.1f}%"
        suffix = "pt" if unit == "index" else "pp"
        return f"{change:+.2f}{suffix}"

    with st.container(border=True):
        st.markdown(f"**{indicator['label']}**  \n:gray[{indicator['frequency']}]")
        if value is None:
            st.write("Data unavailable")
        else:
            display_val = f"{value:,.2f} {unit}" if unit != "%" else f"{value:+.2f}%"
            st.metric(label=f"as of {period}", value=display_val)
            st.caption(f":gray[{prior_label}: {_fmt_change(prior_change)} · YoY: {_fmt_change(yoy_change)}]")
        if len(hist) >= 2:
            fig = px.line(hist.reset_index(), x="date", y="value", height=150)
            fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), showlegend=False,
                               xaxis_title=None, yaxis_title=None)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        else:
            st.caption("History accumulates locally from each refresh — no bulk free source available.")


def _institutional_activity():
    st.subheader("Institutional Activity — Block Deals (Today)")
    deals = institutional.get_block_deals()
    if not deals:
        st.caption("No block deals reported today (or not yet refreshed).")
        return
    rows = []
    for d in deals:
        rows.append({
            "Symbol": d.get("symbol"),
            "Session": d.get("session"),
            "Last Price": d.get("last_price"),
            "% Change": d.get("pchange"),
            "Volume": d.get("volume"),
            "Value (₹)": d.get("value"),
            "Time": d.get("last_update"),
        })
    df = pd.DataFrame(rows).sort_values("Value (₹)", ascending=False)
    st.dataframe(df, hide_index=True, width="stretch")
    st.caption(
        "Large trades (≥ NSE's block deal threshold) reported today. Bulk deals and insider/promoter "
        "shareholding disclosures were also evaluated but NSE's endpoints for those returned no data "
        "across every parameter combination tried during testing — omitted rather than shown broken."
    )


def render():
    _cockpit_strip()
    st.divider()
    _institutional_activity()
    st.divider()
    st.subheader("Macro & High-Frequency Indicators")
    st.caption(
        "GDP and Unemployment (PLFS) are quarterly, not high-frequency, despite being tracked here. "
        "Core CPI and Index of Services Production have no reliable free data source and are omitted "
        "— see README. History builds up locally from first use since no free bulk API exists for "
        "these series; each refresh adds one new dated reading."
    )
    indicators = config.MACRO_INDICATORS
    cols_per_row = 3
    for i in range(0, len(indicators), cols_per_row):
        row_indicators = indicators[i:i + cols_per_row]
        cols = st.columns(cols_per_row)
        for col, indicator in zip(cols, row_indicators):
            with col:
                _indicator_card(indicator)
