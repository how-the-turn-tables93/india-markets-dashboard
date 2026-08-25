"""Lightweight local sentiment scoring for news headlines (VADER + a small
finance-specific lexicon patch). No external API calls, no model download --
keeps the news refresh cheap enough to run every few minutes.
"""
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

_FINANCE_LEXICON = {
    "beats estimates": 2.5, "beat estimates": 2.5, "record profit": 2.5,
    "record high": 2.0, "surges": 2.0, "rally": 1.8, "rallies": 1.8,
    "upgrade": 1.8, "outperform": 1.8, "misses estimates": -2.5,
    "miss estimates": -2.5, "profit warning": -2.5, "record low": -2.0,
    "plunges": -2.2, "tumbles": -2.0, "slump": -1.8, "downgrade": -1.8,
    "default": -2.5, "fraud": -2.8, "probe": -1.5, "scam": -2.8,
    "layoffs": -1.8, "job cuts": -1.8,
}

_analyzer = SentimentIntensityAnalyzer()
_analyzer.lexicon.update(_FINANCE_LEXICON)


def score(text: str):
    """Returns (label, compound_score) where label in {'positive','negative','neutral'}."""
    if not text:
        return "neutral", 0.0
    compound = _analyzer.polarity_scores(text)["compound"]
    if compound >= 0.15:
        label = "positive"
    elif compound <= -0.15:
        label = "negative"
    else:
        label = "neutral"
    return label, compound
