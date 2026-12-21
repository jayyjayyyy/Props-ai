"""Parlay slip toggle and Polymarket US combo matching, create, and fallback."""
import os

import pytest

import polymarket_combos as px


def _leg(**kw):
    base = {
        "sport": "NBA", "event_id": "g1", "market": "Moneyline",
        "selection": "Boston Celtics", "player/team": "Boston Celtics",
        "team": "Boston Celtics", "side": "Boston Celtics", "point": None,
        "home_team": "Boston Celtics", "away_team": "New York Knicks",
        "game": "New York Knicks @ Boston Celtics", "prob": 55,
    }
    base.update(kw)
    return base


def _sides(long_name, other_name, long_desc=None, other_desc=None):
    return [
        {"long": True, "description": long_desc or long_name,
         "team": {"name": long_name, "abbreviation": long_name[:3].upper()}},
        {"long": False, "description": other_desc or other_name,
         "team": {"name": other_name, "abbreviation": other_name[:3].upper()}},
    ]


def _market(**kw):
    base = {
        "symbol": "aec-bos-ml",
        "active": True, "closed": False, "comboEnabled": True,
        "sportsMarketType": "basketball_team_full_game_winner",
        "sportsMarketTypeV2": "SPORTS_MARKET_TYPE_MONEYLINE",
        "line": None,
        "question": "Boston Celtics vs New York Knicks",
        "marketSides": _sides("Boston Celtics", "New York Knicks"),
        "tags": [{"league": {"abbreviation": "NBA"}, "sport": {"name": "Basketball"}}],
    }
    base.update(kw)
    return base


def _prop(**kw):
    base = _market(
        symbol="aec-tatum-pts",
        sportsMarketType="basketball_player_points",
        sportsMarketTypeV2="SPORTS_MARKET_TYPE_PROP",
        line=27.5,
        question="Jayson Tatum points",
        subject={"displayName": "Jayson Tatum"},
        marketSides=[
            {"long": True, "description": "Over"},
            {"long": False, "description": "Under"},
        ],
    )
    base.update(kw)
    return base


class _Resp:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body
        self.text = str(body)

    def json(self):
        return self._body


def test_toggle_adds_and_removes_a_leg():
    row = _leg(market="Points", selection="Jayson Tatum", side="Over", point=27.5,
               **{"player/team": "Jayson Tatum"})
    legs = px.toggle_slip({}, "k", row)
    assert list(legs) == ["k"]
    assert legs["k"]["point"] == 27.5
    assert px.toggle_slip(legs, "k", row) == {}


def test_toggle_replaces_the_same_card_and_respects_the_cap():
    def same(row):
        return (row.get("event_id"), row.get("market"), row.get("side"))

    first = _leg(market="Points", selection="Jayson Tatum", side="Over", point=27.5)
    other = _leg(market="Points", selection="Jayson Tatum", side="Over", point=25.5,
                 event_id="g1")
    third = _leg(market="Rebounds", selection="Nikola Jokic", side="Over", point=12.5,
                 event_id="g2")
    legs = px.toggle_slip({}, "a", first, same_card=same, max_legs=2)
    legs = px.toggle_slip(legs, "b", other, same_card=same, max_legs=2)
    assert list(legs) == ["b"]
    assert legs["b"]["point"] == 25.5
    legs = px.toggle_slip(legs, "c", third, same_card=same, max_legs=1)
    assert "c" not in legs and "b" in legs


def test_moneyline_buy_and_sell():
    markets = [_market()]
    buy = px.match_leg(_leg(), markets)
    sell = px.match_leg(_leg(selection="New York Knicks", side="New York Knicks",
                             team="New York Knicks", **{"player/team": "New York Knicks"}),
                        markets)
    assert buy["status"] == "matched" and buy["side"] == "SIDE_BUY"
    assert buy["symbol"] == "aec-bos-ml"
    assert sell["status"] == "matched" and sell["side"] == "SIDE_SELL"


def test_prop_over_under_and_spread_side():
    over = px.match_leg(_leg(market="Points", selection="Jayson Tatum", side="Over",
                             point=27.5, **{"player/team": "Jayson Tatum"}), [_prop()])
    under = px.match_leg(_leg(market="Points", selection="Jayson Tatum", side="Under",
                              point=27.5, **{"player/team": "Jayson Tatum"}), [_prop()])
    assert over["side"] == "SIDE_BUY" and under["side"] == "SIDE_SELL"
    spread = _market(
        symbol="aec-bos-spread",
        sportsMarketType="basketball_team_full_game_spread",
        sportsMarketTypeV2="SPORTS_MARKET_TYPE_SPREAD",
        line=3.5,
        marketSides=_sides("New York Knicks", "Boston Celtics"),
    )
    hit = px.match_leg(_leg(market="Spread", side="Boston Celtics", point=-3.5), [spread])
    assert hit["status"] == "matched" and hit["side"] == "SIDE_SELL"
    assert hit["symbol"] == "aec-bos-spread"


def test_unmatched_ineligible_and_duplicate_symbol():
    missing = px.match_leg(_leg(market="Points", selection="Nobody Here", side="Over",
                                point=10.5, **{"player/team": "Nobody Here"}), [_prop()])
    assert missing["status"] == "unmatched"
    assert "Not listed" in missing["reason"]
    closed = px.match_leg(_leg(), [_market(closed=True, comboEnabled=True)])
    assert closed["status"] == "ineligible" and "closed" in closed["reason"]
    off = px.match_leg(_leg(), [_market(comboEnabled=False)])
    assert off["status"] == "ineligible" and "not combo-eligible" in off["reason"].lower()
    same = [_prop(), _prop(question="Jayson Tatum points again")]
    legs = [
        _leg(market="Points", selection="Jayson Tatum", side="Over", point=27.5,
             **{"player/team": "Jayson Tatum"}),
        _leg(market="Points", selection="Jayson Tatum", side="Over", point=27.5,
             event_id="g9", **{"player/team": "Jayson Tatum"}),
    ]
    matched = px.match_legs(legs, same)
    assert matched[0]["status"] == "matched"
    assert matched[1]["status"] == "ineligible"
    assert "same market" in matched[1]["reason"]


def test_team_total_and_period_do_not_match_the_full_game_market():
    total = _market(
        symbol="aec-total",
        sportsMarketType="basketball_team_full_game_total",
        sportsMarketTypeV2="SPORTS_MARKET_TYPE_TOTAL",
        line=220.5,
        marketSides=[{"long": True, "description": "Over"},
                     {"long": False, "description": "Under"}],
    )
    game = px.match_leg(_leg(market="Game Total", side="Over", point=220.5), [total])
    team = px.match_leg(_leg(market="Team Total", side="Over", point=110.5), [total])
    half = px.match_leg(_leg(market="1H Spread", side="Boston Celtics", point=-1.5),
                        [_market(sportsMarketType="basketball_team_full_game_spread",
                                 sportsMarketTypeV2="SPORTS_MARKET_TYPE_SPREAD", line=1.5)])
    assert game["status"] == "matched" and game["side"] == "SIDE_BUY"
    assert team["status"] == "unmatched"
    assert half["status"] == "unmatched"


def _creds(token="bearer-token-abcdef"):
    return px.resolve_credentials(env={px.ENV_KEY: token}, secrets={}, session_token="")


def _capture(box):
    def post(url, json, headers, timeout):
        box.append({"url": url, "json": json, "headers": headers})
        return _Resp(200, {"combo": {
            "id": "caoc-test", "legs": json["legs"],
            "state": "INSTRUMENT_STATE_OPEN", "tickSize": 0.001,
        }})
    return post


def test_create_posts_bearer_and_returns_the_combo():
    box = []
    legs = [
        _leg(),
        _leg(market="Points", selection="Jayson Tatum", side="Over", point=27.5,
             event_id="g2", **{"player/team": "Jayson Tatum"}),
    ]
    markets = [_market(), _prop()]
    result = px.submit(legs, markets, _creds(), post=_capture(box))
    assert result["ok"] and result["mode"] == "created"
    assert result["combo"]["id"] == "caoc-test"
    assert result["link"] == "https://polymarket.us/combos/caoc-test"
    assert box[0]["url"] == "https://api.polymarket.us/v1/combos"
    assert box[0]["headers"]["Authorization"] == "Bearer bearer-token-abcdef"
    assert box[0]["json"]["legs"] == [
        {"symbol": "aec-bos-ml", "side": "SIDE_BUY"},
        {"symbol": "aec-tatum-pts", "side": "SIDE_BUY"},
    ]
    assert "did not place an order" in result["message"]
    assert "bearer-token-abcdef" not in result["message"]


def test_invalid_argument_and_quota_are_plain_english():
    legs = [_leg(), _leg(market="Game Total", side="Over", point=220.5, event_id="g2")]
    markets = [
        _market(),
        _market(symbol="aec-total", sportsMarketType="basketball_team_full_game_total",
                sportsMarketTypeV2="SPORTS_MARKET_TYPE_TOTAL", line=220.5,
                marketSides=[{"long": True, "description": "Over"},
                             {"long": False, "description": "Under"}]),
    ]

    def invalid(url, json, headers, timeout):
        return _Resp(400, {"code": "INVALID_ARGUMENT",
                           "message": "legs[1] is already covered by legs[0]"})

    def exhausted(url, json, headers, timeout):
        return _Resp(429, {"code": "RESOURCE_EXHAUSTED",
                           "message": "weekly combo creation limit reached"})

    bad = px.submit(legs, markets, _creds(), post=invalid)
    assert bad["ok"] is False and bad["code"] == "INVALID_ARGUMENT"
    assert "already covered" in bad["message"]
    assert "Nothing was ordered" in bad["message"]
    quota = px.submit(legs, markets, _creds(), post=exhausted)
    assert quota["code"] == "RESOURCE_EXHAUSTED"
    assert "Monday" in quota["message"] and "Nothing was ordered" in quota["message"]
    assert "bearer-token-abcdef" not in quota["message"]


def test_no_key_and_too_few_matches_do_not_post():
    def boom(*args, **kwargs):
        raise AssertionError("posted")

    legs = [_leg(), _leg(market="Points", selection="Jayson Tatum", side="Over",
                         point=27.5, event_id="g2", **{"player/team": "Jayson Tatum"})]
    markets = [_market(), _prop()]
    none = px.resolve_credentials(env={}, secrets={}, session_token="")
    fallback = px.submit(legs, markets, none, post=boom)
    assert fallback["mode"] == "fallback" and fallback["reason"] == "no_key"
    assert "Settings" in fallback["message"]
    assert "https://polymarket.us/combos" in px.checklist(legs, fallback["matches"])
    text = px.card_html(fallback)
    assert "Send to Polymarket Combo" in text
    assert "aec-bos-ml" in text and "Not listed" not in text or "Matched" in text
    one = px.submit([legs[0], _leg(market="Points", selection="Nobody Here", side="Over",
                                   point=3.5, event_id="g8",
                                   **{"player/team": "Nobody Here"})],
                    markets, _creds(), post=boom)
    assert one["reason"] == "need_two"
    assert any(m["status"] == "unmatched" for m in one["matches"])
    assert "not sent" in one["message"]


def test_signed_key_is_not_sent_as_a_bearer_token():
    secret = "c2VjcmV0c2VjcmV0c2VjcmV0c2VjcmV0c2VjcmV0c2Vj"
    creds = px.resolve_credentials(
        env={px.ENV_KEY: f"key_123:{secret}"}, secrets={}, session_token="")
    assert creds["mode"] == "signed" and creds["key_id"] == "key_123"
    seen = {}

    def signer(key_id, raw, method, path):
        seen["secret"] = raw
        return {"X-PM-Access-Key": key_id, "X-PM-Signature": "sig",
                "Content-Type": "application/json"}

    headers = px.auth_headers(creds, "POST", "/v1/combos", signer=signer)
    assert headers["X-PM-Access-Key"] == "key_123"
    assert "Authorization" not in headers
    assert seen["secret"] == secret

    def explode(*args, **kwargs):
        raise RuntimeError(secret)

    real = px.auth_headers
    px.auth_headers = explode
    try:
        failed = px.create_combo(
            [{"symbol": "a", "side": "SIDE_BUY"}, {"symbol": "b", "side": "SIDE_SELL"}],
            creds, post=lambda *a, **k: (_ for _ in ()).throw(AssertionError("posted")))
    finally:
        px.auth_headers = real
    assert secret not in failed["message"]
    assert "Nothing was ordered" in failed["message"]
    assert "posted" not in failed["message"]


def test_session_token_beats_env_and_secrets_and_stays_masked():
    creds = px.resolve_credentials(
        env={px.ENV_KEY: "env-token-zzzz"},
        secrets={px.ENV_KEY: "secret-token-yyyy"},
        session_token="session-token-xxxx")
    assert creds["mode"] == "bearer" and creds["token"] == "session-token-xxxx"
    assert creds["source"] == "session"
    env = px.resolve_credentials(env={px.ENV_KEY: "env-token-zzzz"}, secrets={px.ENV_KEY: "s"},
                                 session_token="")
    assert env["source"] == "env" and env["token"] == "env-token-zzzz"
    stored = px.resolve_credentials(env={}, secrets={px.ENV_KEY: "secret-token-yyyy"},
                                    session_token="  ")
    assert stored["source"] == "secrets"
    assert px.mask_secret("secret-token-yyyy") == "••••yyyy"
    assert "secret-token-yyyy" not in px.mask_secret("secret-token-yyyy")


def test_fetch_uses_the_public_gateway():
    seen = {}

    def get(url, params, timeout):
        seen["url"] = url
        seen["params"] = params
        return _Resp(200, {"markets": [_market()]})

    found = px.fetch_markets(get=get, timeout=3, page=10, pages=1)
    assert seen["url"] == "https://gateway.polymarket.us/v1/markets"
    assert seen["params"]["categories"] == "sports"
    assert found[0]["symbol"] == "aec-bos-ml"


def test_app_wires_the_button_settings_and_slip():
    src = open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8").read()
    actions = src[src.index("def _pm_card_actions"):src.index("def _pm_board")]
    assert 'st.columns(4)' in actions
    assert '"+ Parlay"' in actions and '"✓ Parlay"' in actions
    research = src[src.index("def _pm_research"):src.index("def _pm_tracker")]
    assert '"+ Parlay"' in research and "pm_parlay_research" in research
    assert "polymarket_combo_panel(legs)" in src
    assert 'key="polymarket_us_api_key"' in src
    assert "POLYMARKET_US_API_KEY" in src
    assert "Parlay slip" not in src  # label is built in the module, not hardcoded with a count
    css = open(os.path.join(os.path.dirname(__file__), "..", "ui_propsmadness.py"),
               encoding="utf-8").read()
    assert ".pm-combo" in css and "#10E8A0" in css and "#FF5C7C" in css and "#F5B731" in css
    assert "aec-" not in src and "caoc-" not in src


def test_ed25519_headers_verify():
    pytest.importorskip("cryptography")
    import base64
    from cryptography.hazmat.primitives.asymmetric import ed25519
    key = ed25519.Ed25519PrivateKey.generate()
    raw = key.private_bytes_raw()
    secret = base64.b64encode(raw).decode()
    headers = px.sign_headers("kid", secret, "POST", "/v1/combos", now_ms=1_700_000_000_000)
    assert headers["X-PM-Access-Key"] == "kid"
    assert secret not in headers["X-PM-Signature"]
    pub = key.public_key()
    pub.verify(base64.b64decode(headers["X-PM-Signature"]),
               b"1700000000000POST/v1/combos")
