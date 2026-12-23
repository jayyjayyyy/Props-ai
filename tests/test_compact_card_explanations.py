"""Compact prop cards should retain their rating-factor explanations."""


def test_compact_card_details_include_rating_factor_bars():
    with open("app.py", encoding="utf-8") as fh:
        app = fh.read()
    start = app.index("def card(r, highlight, compact=False, score=None):")
    end = app.index("\ndef show(", start)
    card = app[start:end]
    compact = card[card.index("if compact:"):card.index("return H(f\"\"\"<div class=\\\"tk tk-compact")]
    assert "bars_html(r)" in compact
