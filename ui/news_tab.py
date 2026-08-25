"""Live news + sentiment. Refreshes on its own short timer, independent of
the main manual refresh button, per the user's request to keep news closer
to live while everything else stays static between refreshes.
"""
import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

import config
from src import db, news

_SENTIMENT_EMOJI = {"positive": "🟢", "negative": "🔴", "neutral": "⚪"}


def _maybe_refresh():
    last = db.get_meta("news_last_refresh")
    now = pd.Timestamp.now()
    if last is None or (now - pd.Timestamp(last)) > pd.Timedelta(milliseconds=config.NEWS_AUTOREFRESH_MS):
        with st.spinner("Fetching latest news…"):
            news.fetch_and_store_news()
        db.set_meta("news_last_refresh", now.isoformat())


def render():
    st_autorefresh(interval=config.NEWS_AUTOREFRESH_MS, key="news_autorefresh")
    _maybe_refresh()

    df = news.get_recent_news(limit=60)
    if df.empty:
        st.info("No news fetched yet.")
        return

    counts = df["sentiment_label"].value_counts()
    cols = st.columns(3)
    cols[0].metric("🟢 Positive", int(counts.get("positive", 0)))
    cols[1].metric("⚪ Neutral", int(counts.get("neutral", 0)))
    cols[2].metric("🔴 Negative", int(counts.get("negative", 0)))
    st.caption(f"Auto-refreshes every {config.NEWS_AUTOREFRESH_MS // 60000} min. Sentiment scored locally (VADER + finance lexicon), not by an LLM.")
    st.divider()

    for _, row in df.iterrows():
        emoji = _SENTIMENT_EMOJI.get(row["sentiment_label"], "⚪")
        published = pd.Timestamp(row["published"]).strftime("%d %b %Y, %H:%M")
        st.markdown(f"{emoji} **[{row['title']}]({row['link']})**  \n:gray[{row['source']} · {published}]")
