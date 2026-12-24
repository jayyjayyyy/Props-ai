"""Compact prop cards should retain their rating-factor explanations."""


def test_compact_card_details_include_rating_factor_bars():
    with open("app.py", encoding="utf-8") as fh:
        app = fh.read()
    start = app.index("def card(r, highlight, compact=False, score=None, ticket=False):")
    end = app.index("\ndef show(", start)
    card = app[start:end]
    compact_start = card.index("if compact:")
    detail_start = card.index("detail_bits = ", compact_start)
    detail_end = card.index("return H(", detail_start)
    assert "bars_html(r)" in card[detail_start:detail_end]
