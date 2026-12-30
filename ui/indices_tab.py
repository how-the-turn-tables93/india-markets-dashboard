"""Indices tab: key takeaways, a valuation-vs-growth chart and a scorecard,
with the full returns and valuation table below."""
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config
from src import fundamentals, index_growth, indices, pe_history, trendlyne_import

# Below this share of constituents found in the export, growth isn't representative.
MIN_COVERAGE = 0.7
_VALUATION_STYLE = {
    "Cheap": ("#0aac23", "circle"),
    "Fair": ("#878787", "diamond"),
    "Overheated": ("#dc3c3d", "triangle-up"),
}
_GREEN, _RED = "rgba(10,172,35,0.22)", "rgba(220,60,61,0.22)"


def _fmt_pct(v):
    if v is None or pd.isna(v):
        return "—"
    return f"{v:+.2f}%"


def _fmt_num(v, decimals=2):
    if v is None or pd.isna(v):
        return "—"
    return f"{v:.{decimals}f}"


def _valuation_label(percentile):
    if percentile is None:
        return None
    if percentile < config.CHEAP_PE_PERCENTILE:
        return "Cheap"
    if percentile > config.OVERHEATED_PE_PERCENTILE:
        return "Overheated"
    return "Fair"


def _growth_label(profit_growth):
    if profit_growth is None:
        return None
    if profit_growth >= config.STRONG_GROWTH_PCT:
        return "strong growth"
    return "modest growth" if profit_growth >= 0 else "profits falling"


def _short(name):
    """'NIFTY IT' -> 'IT', but keeps 'Nifty 50' readable."""
    rest = name.removeprefix("NIFTY ").replace("FINANCIAL SERVICES", "FIN. SERVICES")
    return f"Nifty {rest}" if rest[0].isdigit() else rest


def _collect():
    """One dict per index with everything the visuals and tables need."""
    snapshot_df = trendlyne_import.get_snapshot()
    universe = None if snapshot_df.empty else index_growth.add_year_ago(snapshot_df)
    out = []
    for group, index_list in (("Broad", config.BROAD_INDICES), ("Sector", config.SECTORAL_INDICES)):
        for idx in index_list:
            nse_name = idx.get("nse_name")
            snap = fundamentals.get_snapshot(nse_name)
            pe = snap.get("pe") if snap else None
            median, weeks = pe_history.median_pe(nse_name)
            patchy = median is not None and weeks < pe_history.MIN_WEEKS
            growth = (
                index_growth.compute_growth(idx["key"], universe) if universe is not None else None
            )
            covered = bool(growth) and growth["n_matched"] >= MIN_COVERAGE * growth["n_constituents"]
            percentile = pe_history.percentile(nse_name, pe)
            out.append({
                "idx": idx, "group": group, "name": idx["key"], "snapshot": snap, "pe": pe,
                "median": median, "patchy": patchy, "percentile": percentile,
                "premium": (pe / median - 1) * 100 if pe and median and not patchy else None,
                "growth": growth, "covered": covered,
                "revenue": growth["revenue_growth"] if covered else None,
                "profit": growth["profit_growth"] if covered else None,
                "valuation": _valuation_label(percentile),
            })
    return out


def _verdict(row):
    parts = [row["valuation"] or "No valuation", _growth_label(row["profit"]) or "no growth data"]
    return " · ".join(parts)


def _takeaways(rows):
    sectors = [r for r in rows if r["group"] == "Sector"]

    def names(items, detail):
        return ", ".join(f"{_short(r['name'])} ({detail(r)})" for r in items) or "none"

    fastest = sorted((r for r in sectors if r["profit"] is not None),
                     key=lambda r: r["profit"], reverse=True)[:3]
    sweet = [r for r in sectors if r["valuation"] == "Cheap"
             and (r["profit"] or 0) >= config.STRONG_GROWTH_PCT]
    cheap = [r for r in rows if r["valuation"] == "Cheap"]
    hot = [r for r in rows if r["valuation"] == "Overheated"]
    falling = [r for r in sectors if r["profit"] is not None and r["profit"] < 0]

    def pct_text(r):
        return f"{r['percentile']:.0f}"

    st.markdown(
        f"- **Fastest profit growth:** {names(fastest, lambda r: f'{r['profit']:+.0f}%')}\n"
        f"- **Cheap and growing strongly:** {names(sweet, lambda r: f'profit {r['profit']:+.0f}%')}\n"
        f"- **Cheap** (5-year PE percentile): {names(cheap, pct_text)}\n"
        f"- **Overheated** (5-year PE percentile): {names(hot, pct_text)}\n"
        f"- **Profits falling:** {names(falling, lambda r: f'{r['profit']:+.0f}%')}"
    )


def _chart(rows):
    col1, col2 = st.columns(2)
    measure = col1.radio("Growth measure", ["Profit", "Revenue"], horizontal=True)
    group = col2.radio("Indices", ["Sector", "Broad"], horizontal=True)
    key = measure.lower()
    points = [r for r in rows
              if r["group"] == group and r[key] is not None and r["premium"] is not None]
    if not points:
        st.info("No growth or valuation data yet — import a Trendlyne export and press Refresh Data.")
        return

    fig = go.Figure()
    positions = ["top center", "bottom center", "middle right", "middle left"]
    ordered = sorted(points, key=lambda r: (r["premium"], r[key]))
    place = {r["name"]: positions[i % len(positions)] for i, r in enumerate(ordered)}
    for label, (colour, symbol) in _VALUATION_STYLE.items():
        subset = [r for r in points if r["valuation"] == label]
        if not subset:
            continue
        fig.add_scatter(
            x=[r["premium"] for r in subset], y=[r[key] for r in subset],
            mode="markers+text", name=label,
            text=[_short(r["name"]) for r in subset],
            textposition=[place[r["name"]] for r in subset],
            marker=dict(size=12, color=colour, symbol=symbol),
            customdata=[[r["pe"], r["median"], r["percentile"]] for r in subset],
            hovertemplate=(
                "<b>%{text}</b><br>PE %{customdata[0]:.1f} vs 5Y median %{customdata[1]:.1f}"
                "<br>above %{customdata[2]:.0f}% of 5Y readings"
                f"<br>{measure} growth %{{y:+.1f}}%<extra></extra>"
            ),
        )
    fig.add_vline(x=0, line_dash="dash", line_color="#878787")
    fig.add_hline(y=config.STRONG_GROWTH_PCT, line_dash="dash", line_color="#878787")
    for x, y, text in ((0, 1, "Cheaper and growing"), (1, 1, "Expensive and growing"),
                       (0, 0, "Cheaper, slow growth"), (1, 0, "Expensive, slow growth")):
        fig.add_annotation(
            x=x, y=y, xref="paper", yref="paper", text=f"<b>{text}</b>", showarrow=False,
            xanchor="left" if x == 0 else "right", yanchor="top" if y == 1 else "bottom",
        )
    xs, ys = [r["premium"] for r in points], [r[key] for r in points]
    pad_x = (max(xs + [0]) - min(xs + [0])) * 0.12 + 4
    low, high = min(ys + [0]), max(ys + [config.STRONG_GROWTH_PCT])
    pad_y = (high - low) * 0.15 + 3
    fig.update_xaxes(title="PE compared with its own 5-year median", ticksuffix="%",
                     range=[min(xs + [0]) - pad_x, max(xs + [0]) + pad_x], zeroline=False)
    fig.update_yaxes(title=f"{measure} growth, year on year", ticksuffix="%",
                     range=[low - pad_y, high + pad_y])
    fig.update_layout(height=520, margin=dict(l=0, r=0, t=30, b=0),
                      legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    st.caption(
        f"Colour and shape show the 5-year PE percentile: cheap below {config.CHEAP_PE_PERCENTILE}, "
        f"overheated above {config.OVERHEATED_PE_PERCENTILE}. The dashed lines mark the 5-year "
        f"median PE and {config.STRONG_GROWTH_PCT}% growth. Hover a point for the figures."
    )


def _scorecard(rows):
    records = []
    for r in rows:
        if r["idx"].get("nse_name") is None:
            continue  # SENSEX has no valuation history or constituent data
        g = r["growth"]
        records.append({
            "Index": r["name"],
            "Verdict": _verdict(r),
            "Revenue growth %": r["revenue"],
            "Profit growth %": r["profit"],
            "Op. margin change (pts)": g["margin_change"] if r["covered"] else None,
            "PE": r["pe"],
            "5Y median PE": r["median"],
            "PE percentile (5Y)": r["percentile"],
            "1Y return %": (r["snapshot"] or {}).get("change_1y"),
            "One-offs excluded": len(g["excluded"]) if g else None,
        })
    df = pd.DataFrame(records)
    numeric = [c for c in df.columns if c not in ("Index", "Verdict")]
    df[numeric] = df[numeric].apply(pd.to_numeric, errors="coerce")

    def sign(v):
        if pd.isna(v) or v == 0:
            return ""
        return f"background-color: {_GREEN if v > 0 else _RED}"

    def valuation(v):
        if pd.isna(v):
            return ""
        if v < config.CHEAP_PE_PERCENTILE:
            return f"background-color: {_GREEN}"
        return f"background-color: {_RED}" if v > config.OVERHEATED_PE_PERCENTILE else ""

    styled = (
        df.style
        .map(sign, subset=["Revenue growth %", "Profit growth %", "Op. margin change (pts)",
                           "1Y return %"])
        .map(valuation, subset=["PE percentile (5Y)"])
        .format({"Revenue growth %": "{:+.1f}", "Profit growth %": "{:+.1f}",
                 "Op. margin change (pts)": "{:+.1f}", "PE": "{:.1f}", "5Y median PE": "{:.1f}",
                 "PE percentile (5Y)": "{:.0f}", "1Y return %": "{:+.1f}",
                 "One-offs excluded": "{:.0f}"}, na_rep="—")
    )
    st.dataframe(styled, hide_index=True, width="stretch", height=36 * (len(df) + 1) + 3,
                 placeholder="—")


def _detail_table(rows, custom_range):
    records = []
    for r in rows:
        idx, snapshot, g = r["idx"], r["snapshot"], r["growth"]
        rets = indices.compute_returns(idx["ticker"], custom_range=custom_range, snapshot=snapshot)
        row = {
            "Index": idx["key"],
            "Last": _fmt_num(rets.get("last_price"), 1),
            **{p: _fmt_pct(rets.get(p)) for p in config.RETURN_PERIODS},
        }
        if custom_range:
            row["Custom"] = _fmt_pct(rets.get("custom"))
        row["PE"] = _fmt_num(r["pe"])
        row["5Y Median PE"] = _fmt_num(r["median"]) + ("*" if r["patchy"] else "")
        row["PE vs 5Y Median"] = _fmt_pct(r["premium"])
        row["P/BV"] = _fmt_num(snapshot.get("pb")) if snapshot else "—"
        row["Div Yield %"] = _fmt_num(snapshot.get("dy")) if snapshot else "—"
        row["Revenue Growth (YoY)"] = _fmt_pct(g["revenue_growth"]) if g else "—"
        row["PAT Growth (YoY)"] = _fmt_pct(g["profit_growth"]) if g else "—"
        row["PEG (TTM)"] = _fmt_num(g["peg_ttm"]) if g else "—"
        row["Constituent Coverage"] = f"{g['n_matched']}/{g['n_constituents']}" if g else "—"
        row["Reported Latest Qtr"] = f"{g['n_reported_latest_quarter']}/{g['n_matched']}" if g else "—"

        last_price = rets.get("last_price")
        year_high = snapshot.get("year_high") if snapshot else None
        year_low = snapshot.get("year_low") if snapshot else None
        row["% from 52W High"] = (
            _fmt_pct((last_price / year_high - 1) * 100) if last_price and year_high else "—"
        )
        row["% from 52W Low"] = (
            _fmt_pct((last_price / year_low - 1) * 100) if last_price and year_low else "—"
        )
        row["Breadth (Adv/Dec)"] = (
            f"{snapshot['advances']}/{snapshot['declines']}"
            if snapshot and snapshot.get("advances") is not None else "—"
        )
        records.append(row)
    st.dataframe(pd.DataFrame(records), hide_index=True, width="stretch")


def _one_offs(rows):
    """Every company left out of any index's profit growth, listed once."""
    found = {}
    for r in rows:
        for x in (r["growth"] or {}).get("excluded", []):
            found.setdefault(x["nse_code"], (x, []))[1].append(_short(r["name"]))
    if not found:
        return
    table = pd.DataFrame([
        {"Company": code, "Profit, latest qtr (₹ cr)": x["net_profit_qtr"],
         "Profit, year ago (₹ cr)": x["profit_then"], "Left out of": ", ".join(where)}
        for code, (x, where) in found.items()
    ]).sort_values("Profit, year ago (₹ cr)", key=abs, ascending=False)
    with st.expander(f"Companies left out of profit growth as one-offs ({len(table)})"):
        st.caption(
            "Left out when the gap between net margin and operating margin moved by more than "
            f"{config.ONE_OFF_MARGIN_POINTS} points year on year. This is a screen, not a review of "
            "each company's accounts, so check the large ones. Year-ago profit is worked back from "
            "Trendlyne's growth figure."
        )
        st.dataframe(table, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%.0f")
                                    for c in table.columns if "₹" in c})


def render():
    rows = _collect()
    has_data = any(r["growth"] for r in rows)

    if not has_data:
        st.info(
            "No Trendlyne data yet, so growth figures are empty. Import an export (see the Screener "
            "tab) and press Refresh Data."
        )
    else:
        quarter = trendlyne_import.latest_completed_quarter_end().strftime("%b %Y")
        st.caption(
            f"Growth is each company's latest reported quarter against a year earlier, data as of "
            f"{trendlyne_import.get_import_date()}. Latest completed quarter: {quarter}."
        )
        if not any(r["growth"] and r["growth"]["has_margins"] for r in rows):
            st.warning(
                "The imported data has no operating margins, so one-offs can't be detected. "
                "Press Refresh Data (or upload the export again) to re-read the file."
            )

    st.subheader("Key takeaways")
    _takeaways(rows)

    st.subheader("Valuation against growth")
    _chart(rows)

    st.subheader("Scorecard")
    _scorecard(rows)
    st.caption(
        f"Verdict: valuation from the 5-year PE percentile, growth from profit growth "
        f"(strong at {config.STRONG_GROWTH_PCT}% or more). A low PE on its own doesn't make an index "
        "cheap if growth is weak. Indices with patchy PE history or under "
        f"{MIN_COVERAGE:.0%} of constituents in the export get no verdict on that measure."
    )
    _one_offs(rows)

    with st.expander("Detailed returns and valuation table"):
        col1, col2 = st.columns(2)
        use_custom = st.checkbox("Add a custom period return")
        start = col1.date_input("Start date", value=date.today() - timedelta(days=90),
                                key="custom_start")
        end = col2.date_input("End date", value=date.today(), key="custom_end")
        _detail_table(rows, (start, end) if use_custom and start < end else None)
        st.caption(
            "Returns, PE, P/BV, dividend yield and breadth are NSE snapshot values; 2Y/5Y returns "
            "come from cached daily prices. Revenue and PAT growth are total-on-total across the "
            "index's official constituents, not weighted by free float. PEG is a market-cap-weighted "
            "average of Trendlyne's per-company PEG and can be distorted by negative values. "
            "\\* marks a median built on patchy PE history."
        )
