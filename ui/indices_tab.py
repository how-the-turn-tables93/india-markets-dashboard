"""Broad + sectoral index returns and valuation table."""
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import config
from src import fundamentals, index_growth, indices, pe_history, trendlyne_import


def _fmt_pct(v):
    if v is None or pd.isna(v):
        return "—"
    return f"{v:+.2f}%"


def _fmt_num(v, decimals=2):
    if v is None or pd.isna(v):
        return "—"
    return f"{v:.{decimals}f}"


def _build_table(index_list, custom_range):
    records = []
    for idx in index_list:
        snapshot = fundamentals.get_snapshot(idx.get("nse_name"))
        rets = indices.compute_returns(idx["ticker"], custom_range=custom_range, snapshot=snapshot)

        row = {
            "Index": idx["key"],
            "Last": _fmt_num(rets.get("last_price"), 1),
            "1D": _fmt_pct(rets.get("1D")),
            "1W": _fmt_pct(rets.get("1W")),
            "1M": _fmt_pct(rets.get("1M")),
            "1Y": _fmt_pct(rets.get("1Y")),
            "2Y": _fmt_pct(rets.get("2Y")),
            "5Y": _fmt_pct(rets.get("5Y")),
        }
        if custom_range:
            row["Custom"] = _fmt_pct(rets.get("custom"))
        row["PE"] = _fmt_num(snapshot.get("pe")) if snapshot else "—"
        median, weeks = pe_history.median_pe(idx.get("nse_name"))
        current_pe = snapshot.get("pe") if snapshot else None
        patchy = median is not None and weeks < pe_history.MIN_WEEKS
        row["5Y Median PE"] = _fmt_num(median) + ("*" if patchy else "")
        row["PE vs 5Y Median"] = (
            _fmt_pct((current_pe / median - 1) * 100) if current_pe and median and not patchy else "—"
        )
        row["P/BV"] = _fmt_num(snapshot.get("pb")) if snapshot else "—"
        row["Div Yield %"] = _fmt_num(snapshot.get("dy")) if snapshot else "—"

        weighted = index_growth.compute_weighted_growth(idx["key"])
        if weighted:
            row["Revenue Growth (YoY)"] = _fmt_pct(weighted["revenue_yoy_growth"])
            row["PAT Growth (YoY)"] = _fmt_pct(weighted["net_profit_yoy_growth"])
            row["PEG (TTM)"] = _fmt_num(weighted["peg_ttm"]) if weighted["peg_ttm"] is not None else "—"
            row["Constituent Coverage"] = f"{weighted['n_matched']}/{weighted['n_constituents']}"
            row["Reported Latest Qtr"] = f"{weighted['n_reported_latest_quarter']}/{weighted['n_matched']}"
        else:
            price_series = indices.get_price_series(idx["ticker"])
            growth, peg, _note = fundamentals.approx_growth_and_peg(idx.get("nse_name"), price_series)
            row["Revenue Growth (YoY)"] = "—"
            row["PAT Growth (YoY)"] = _fmt_pct(growth) + " (approx.)" if growth is not None else "—"
            row["PEG (TTM)"] = (_fmt_num(peg) + " (approx.)") if peg is not None else "—"
            row["Constituent Coverage"] = "—"
            row["Reported Latest Qtr"] = "—"

        last_price = rets.get("last_price")
        year_high = snapshot.get("year_high") if snapshot else None
        year_low = snapshot.get("year_low") if snapshot else None
        row["% from 52W High"] = (
            _fmt_pct((last_price / year_high - 1) * 100) if last_price and year_high else "—"
        )
        row["% from 52W Low"] = (
            _fmt_pct((last_price / year_low - 1) * 100) if last_price and year_low else "—"
        )
        if snapshot and snapshot.get("advances") is not None:
            row["Breadth (Adv/Dec)"] = f"{snapshot['advances']}/{snapshot['declines']}"
        else:
            row["Breadth (Adv/Dec)"] = "—"
        records.append(row)
    return pd.DataFrame(records)


def render():
    st.caption(
        "1D/1W/1M/1Y returns, PE, P/BV, dividend yield and breadth are live NSE snapshot values. "
        "2Y/5Y are computed from locally cached daily prices."
    )

    has_import = not trendlyne_import.get_snapshot().empty
    if has_import:
        target_quarter = trendlyne_import.latest_completed_quarter_end().strftime("%b %Y")
        st.caption(
            "**Revenue/PAT Growth and PEG are real, constituent-weighted figures** — each index's "
            "official constituent list weighted by market cap, using Trendlyne's per-stock growth data. "
            f"\"Reported Latest Qtr\" shows how many constituents have results in for the **{target_quarter}** "
            "quarter (the most recently completed one) vs. still showing an older quarter. "
            "Rows marked \"(approx.)\" (SENSEX only — no free constituent list found) fall back to a "
            "cruder Price÷PE-derived estimate. See method note below the tables."
        )
    else:
        st.caption(
            "No Trendlyne import found — Revenue/PAT Growth and PEG will show the cruder Price÷PE-"
            "derived approximation for every index until you import a Trendlyne export. See README."
        )

    with st.expander("Custom period return"):
        col1, col2 = st.columns(2)
        default_start = date.today() - timedelta(days=90)
        start = col1.date_input("Start date", value=default_start, key="custom_start")
        end = col2.date_input("End date", value=date.today(), key="custom_end")
        custom_range = (start, end) if start < end else None

    st.subheader("Broad Market Indices")
    st.dataframe(_build_table(config.BROAD_INDICES, custom_range), hide_index=True, width="stretch")

    st.subheader("Sectoral Indices")
    st.dataframe(_build_table(config.SECTORAL_INDICES, custom_range), hide_index=True, width="stretch")

    st.caption(
        "**5Y Median PE:** median of NSE's published index P/E, one reading per week over the last "
        "5 years. **PE vs 5Y Median** shows today's premium (+) or discount (−) to it. Index "
        "membership changes over time, and SENSEX (a BSE index) has no figure. **\\*** marks a median built on patchy data (NSE "
        "publishes no P/E while an index is loss-making, as Nifty Media was for much of the period), "
        "so no premium/discount is shown."
    )
    st.caption(
        "**Revenue/PAT Growth & PEG methodology:** each index's official NSE constituent list, "
        "weighted by each constituent's *total* market cap (Trendlyne export) as a proxy for its true "
        "*free-float* index weight — free-float weights aren't published free anywhere, so this "
        "over-weights companies with large promoter/government holdings relative to their real index "
        "weight (notably PSU banks). \"Constituent Coverage\" shows how many of the index's official "
        "constituents were found in your Trendlyne import (usually all of them; occasional gaps are "
        "smaller/newer listings not yet in that export). \"Reported Latest Qtr\" (of those matched "
        "constituents) tells you how much of the growth blend is genuinely current — a low count right "
        "after quarter-end is normal (most companies haven't reported yet), but a persistently low count "
        "well into the reporting season means the growth figure is still mostly last quarter's data. "
        "PEG can come out negative or extreme when "
        "growth is negative or near zero — not meaningful as a \"cheap vs. expensive\" signal in that "
        "case, just report the number as computed. This data is only as fresh as your last Trendlyne "
        "export.\n\n"
        "**\"(approx.)\" fallback** (SENSEX, or every index if no Trendlyne import exists): PAT growth "
        "≈ YoY change in (Price ÷ PE), a much cruder proxy — no real revenue-growth equivalent exists "
        "for this fallback. Some sectoral indices (Private Bank, Healthcare, Oil & Gas, Consumer "
        "Durables) also aren't available as NSE indices via the free price data source used, so they "
        "don't appear in this table at all."
    )
