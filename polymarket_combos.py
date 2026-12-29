"""Polymarket US combo builder for the parlay slip.

Creates or retrieves a canonical combo instrument. Never places an order.

Verified against the Polymarket US docs (retail combos overview, authentication,
and the public markets gateway):

- Combos live on the retail API: POST https://api.polymarket.us/v1/combos
  with {"legs": [{"symbol", "side": "SIDE_BUY"|"SIDE_SELL"}, ...]} (2–50
  unique legs). The same call returns an existing canonical combo.
- Retail trading auth is an Ed25519 signature (X-PM-Access-Key,
  X-PM-Timestamp, X-PM-Signature) when a developer Key ID and secret are
  both available. A single access token is sent as Authorization: Bearer.
- Open sports markets are public: GET https://gateway.polymarket.us/v1/markets
  Match on sportsMarketType / sportsMarketTypeV2, line, and marketSides.
  Symbol text is not parsed; the symbol field the combo call needs is read
  off the market when the gateway provides one.
"""
import base64
import os
import re
import time
import unicodedata

RETAIL_BASE = "https://api.polymarket.us"
GATEWAY_BASE = "https://gateway.polymarket.us"
COMBOS_PATH = "/v1/combos"
COMBOS_HOME = "https://polymarket.us/combos"
ENV_KEY = "POLYMARKET_US_API_KEY"
ENV_KEY_ID = "POLYMARKET_US_KEY_ID"

SPORT_PREFIX = {
    "NBA": "basketball", "NCAAB": "basketball",
    "NFL": "football", "NCAAF": "football",
    "NHL": "hockey", "MLB": "baseball",
}

# App market name -> sportsMarketType, keyed by the sport prefix.
PROP_TYPES = {
    "points": {"basketball": "basketball_player_points", "hockey": "hockey_player_points"},
    "rebounds": {"basketball": "basketball_player_rebounds"},
    "assists": {"basketball": "basketball_player_assists", "hockey": "hockey_player_assists"},
    "3pm": {"basketball": "basketball_player_threes"},
    "threes": {"basketball": "basketball_player_threes"},
    "pts+reb+ast": {"basketball": "basketball_player_points_rebounds_assists"},
    "pts+reb": {"basketball": "basketball_player_points_rebounds"},
    "pts+ast": {"basketball": "basketball_player_points_assists"},
    "reb+ast": {"basketball": "basketball_player_rebounds_assists"},
    "blocks": {"basketball": "basketball_player_blocks"},
    "steals": {"basketball": "basketball_player_steals"},
    "receptions": {"football": "football_player_receptions"},
    "pass yds": {"football": "football_player_passing_yards"},
    "rush yds": {"football": "football_player_rushing_yards"},
    "rec yds": {"football": "football_player_receiving_yards"},
    "pass tds": {"football": "football_player_passing_touchdowns"},
    "anytime td": {"football": "football_player_anytime_touchdown"},
    "hits": {"baseball": "baseball_player_hits"},
    "total bases": {"baseball": "baseball_player_total_bases"},
    "strikeouts": {"baseball": "baseball_player_strikeouts"},
    "goals": {"hockey": "hockey_player_goals"},
    "shots on goal": {"hockey": "hockey_player_shots_on_goal"},
    "saves": {"hockey": "hockey_player_saves"},
}

_PERIOD = (
    ("1h", ("1h", "first_half", "first half")),
    ("1q", ("1q", "first_quarter", "first quarter")),
    ("1p", ("1p", "first_period", "first period")),
)


def toggle_slip(legs, key, row, same_card=None, max_legs=12, render=None):
    """Add or remove one parlay leg. Returns a new dict; does not mutate legs.

    The same card (same game, market, and side, any line) replaces the leg
    already on the slip. At the cap, a new card is left off and the slip
    is unchanged.
    """
    out = dict(legs) if isinstance(legs, dict) else {}
    key = str(key or "")
    if key and key in out:
        out.pop(key, None)
        return out
    if render is not None:
        try:
            row = render(row)
        except Exception:
            row = None
    if not isinstance(row, dict) or not key:
        return out
    if same_card is not None:
        try:
            ident = same_card(row)
        except Exception:
            ident = None
        if ident is not None:
            for old, leg in list(out.items()):
                try:
                    if same_card(leg) == ident:
                        out.pop(old, None)
                except Exception:
                    continue
    try:
        cap = int(max_legs)
    except (TypeError, ValueError):
        cap = 12
    if cap < 1 or len(out) >= cap:
        return out
    out[key] = row
    return out


def _norm(value):
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9+]+", " ", text.lower()).strip()


def _num(value):
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or abs(num) > 100000:
        return None
    return num


def leg_kind(leg):
    market = _norm(leg.get("market") if isinstance(leg, dict) else "")
    if "moneyline" in market:
        return "moneyline"
    if "spread" in market:
        return "spread"
    if market == "team total" or market.endswith("team total"):
        return "team_total"
    if "total" in market:
        return "total"
    return "prop"


def _period(market):
    name = _norm(market)
    for key, hints in _PERIOD:
        if name.startswith(key) or any(h in name for h in hints):
            return key
    return ""


def _game_teams(leg):
    home = str(leg.get("home_team") or "").strip()
    away = str(leg.get("away_team") or "").strip()
    if home and away:
        return away, home
    game = str(leg.get("game") or "")
    if " @ " in game:
        left, right = game.split(" @ ", 1)
        return left.strip(), right.strip()
    return away, home


def _mascot(name):
    parts = [p for p in _norm(name).split() if p]
    if not parts:
        return ""
    if len(parts) >= 2 and parts[-1] in ("fc", "sc"):
        return parts[-2]
    return parts[-1]


def _blob(market):
    parts = [
        market.get("question"), market.get("title"), market.get("titleShort"),
        market.get("slug"), market.get("sportsMarketType"),
    ]
    subject = market.get("subject") if isinstance(market.get("subject"), dict) else {}
    parts.extend((subject.get("displayName"), subject.get("name")))
    for side in market.get("marketSides") or []:
        if not isinstance(side, dict):
            continue
        parts.append(side.get("description"))
        team = side.get("team") if isinstance(side.get("team"), dict) else {}
        parts.extend((team.get("name"), team.get("safeName"), team.get("abbreviation"),
                      team.get("displayAbbreviation")))
    return _norm(" ".join(str(p) for p in parts if p))


def _named(name, blob):
    token = _mascot(name)
    if token and token in blob.split():
        return True
    full = _norm(name)
    return bool(full) and full in blob


def _player_in(name, blob):
    parts = [p for p in _norm(name).split() if len(p) > 1]
    return bool(parts) and all(p in blob for p in parts)


def market_symbol(market):
    """Tradable symbol for POST /v1/combos. Prefer an explicit symbol field."""
    if not isinstance(market, dict):
        return ""
    if market.get("symbol"):
        return str(market["symbol"]).strip()
    meta = market.get("metadata") if isinstance(market.get("metadata"), dict) else {}
    if meta.get("symbol"):
        return str(meta["symbol"]).strip()
    for side in market.get("marketSides") or []:
        if not isinstance(side, dict):
            continue
        kind = str(side.get("marketSideType") or "")
        if side.get("identifier") and ("INSTRUMENT" in kind or kind == ""):
            # Retail sides are often ERC1155. Only an INSTRUMENT identifier
            # is a combo symbol; an empty type is not guessed.
            if "INSTRUMENT" in kind:
                return str(side["identifier"]).strip()
    return ""


def _sport_ok(market, sport):
    if not sport:
        return True
    prefix = SPORT_PREFIX.get(sport.upper(), "")
    raw = str(market.get("sportsMarketType") or "")
    if prefix and raw.startswith(prefix + "_"):
        return True
    for tag in market.get("tags") or []:
        if not isinstance(tag, dict):
            continue
        league = tag.get("league") if isinstance(tag.get("league"), dict) else {}
        abbr = str(league.get("abbreviation") or "").upper()
        label = str(tag.get("label") or "").upper()
        if abbr == sport.upper() or label == sport.upper():
            return True
        sport_name = ""
        if isinstance(tag.get("sport"), dict):
            sport_name = str(tag["sport"].get("name") or "").lower()
        if prefix and prefix in sport_name:
            return True
    if not raw and not market.get("tags"):
        return True
    return False


def _expected_prop(sport, market_name):
    prefix = SPORT_PREFIX.get((sport or "").upper(), "")
    return (PROP_TYPES.get(_norm(market_name)) or {}).get(prefix, "")


def _type_ok(market, leg, kind):
    raw = str(market.get("sportsMarketType") or "")
    low = raw.lower().replace("-", "_")
    v2 = str(market.get("sportsMarketTypeV2") or "").upper()
    period = _period(leg.get("market"))
    period_hit = any(h.replace(" ", "_") in low or h in low for _, hints in _PERIOD for h in hints)
    if period:
        hints = dict(_PERIOD).get(period, ())
        if not any(h.replace(" ", "_") in low or h in low for h in hints):
            return False
    elif period_hit or any(bit in low for bit in ("_1h_", "_1q_", "_1p_", "first_half", "first_quarter", "first_period")):
        return False
    if kind == "moneyline":
        return low.endswith("winner") or low in ("moneyline",) or v2.endswith("MONEYLINE")
    if kind == "spread":
        return "spread" in low or v2.endswith("SPREAD")
    if kind == "team_total":
        return "team_total" in low
    if kind == "total":
        if "team_total" in low:
            return False
        return "total" in low or v2.endswith("TOTAL")
    if "MONEYLINE" in v2 or "SPREAD" in v2 or v2.endswith("TOTAL") or "FUTURE" in v2:
        return False
    expected = _expected_prop(leg.get("sport"), leg.get("market"))
    words = [w for w in _norm(leg.get("market")).split() if len(w) > 2]
    blob = _blob(market)
    words_ok = bool(words) and all(w in blob for w in words)
    if expected:
        if low == expected:
            return True
        # No fine-grained type: the question still has to name the prop.
        if not low and (not v2 or v2.endswith("PROP")):
            return words_ok
        return False
    if low and "_player_" not in low and "prop" not in low and not v2.endswith("PROP"):
        return False
    return words_ok


def _who_ok(market, leg, kind):
    blob = _blob(market)
    if kind == "prop":
        who = leg.get("selection") or leg.get("player/team") or leg.get("player")
        if not _player_in(who, blob):
            return False
        return True
    away, home = _game_teams(leg)
    if kind in ("moneyline", "spread", "total"):
        if away and home:
            return _named(away, blob) and _named(home, blob)
        team = leg.get("team") or leg.get("selection") or leg.get("side")
        return _named(team, blob)
    team = leg.get("team") or leg.get("selection") or leg.get("side")
    return _named(team, blob)


def _line_ok(market, leg, kind):
    posted = _num(market.get("line"))
    if posted is None:
        meta = market.get("metadata") if isinstance(market.get("metadata"), dict) else {}
        posted = _num(meta.get("outcome_strike") or meta.get("line"))
    want = _num(leg.get("point"))
    if kind == "moneyline":
        return posted is None or abs(posted) < 0.01
    if want is None:
        return False
    if posted is None:
        return False
    if abs(abs(want) - abs(posted)) >= 0.011:
        return False
    if kind == "spread" and abs(want) > 0.011:
        # The posted line is the long side's. A "Celtics -1.5" leg is the
        # long side of a Celtics -1.5 market or the short side of Knicks
        # +1.5, never the short side of Knicks -1.5 (that sells Celtics
        # +1.5, the opposite bet; Dec 23 2026 review).
        sides = [x for x in (market.get("marketSides") or []) if isinstance(x, dict)]
        long = next((x for x in sides if x.get("long") is True), None)
        team = leg.get("side") or leg.get("selection") or leg.get("team") or ""
        if long is not None and team:
            is_long = _named(team, _side_text(long))
            return abs(want - (posted if is_long else -posted)) < 0.011
    return True


def _side_text(side):
    team = side.get("team") if isinstance(side.get("team"), dict) else {}
    return _norm(" ".join(str(x) for x in (
        side.get("description"), team.get("name"), team.get("safeName"),
        team.get("abbreviation")) if x))


def choose_side(leg, market, kind):
    """SIDE_BUY takes the long outcome. SIDE_SELL takes the other one."""
    sides = [s for s in (market.get("marketSides") or []) if isinstance(s, dict)]
    longs = [s for s in sides if s.get("long") is True]
    long = longs[0] if longs else None
    if kind in ("total", "prop", "team_total"):
        want = _norm(leg.get("side"))
        if want in ("o", "higher", "yes"):
            want = "over" if want != "yes" else "yes"
        elif want in ("u", "lower", "no"):
            want = "under" if want != "no" else "no"
        if want not in ("over", "under", "yes", "no"):
            return None
        if long is None:
            if want in ("over", "yes"):
                return "SIDE_BUY"
            return "SIDE_SELL"
        text = _side_text(long)
        if want in text.split() or want in text:
            # "over" inside "under" is a substring trap: compare tokens.
            tokens = text.split()
            if want in tokens:
                return "SIDE_BUY"
        other = "under" if want == "over" else "over" if want == "under" else (
            "no" if want == "yes" else "yes")
        if other in text.split():
            return "SIDE_SELL"
        return None
    want_name = leg.get("side") or leg.get("selection") or leg.get("team") or ""
    if long is not None and _named(want_name, _side_text(long)):
        return "SIDE_BUY"
    for side in sides:
        if side is long:
            continue
        if _named(want_name, _side_text(side)):
            return "SIDE_SELL"
    return None


def _eligibility(market):
    if market.get("closed") is True or market.get("archived") is True or market.get("active") is False:
        return "closed"
    status = str(market.get("status") or "").upper()
    if any(bit in status for bit in ("CLOSED", "SETTLED", "RESOLVED", "DETERMINED")):
        return "closed"
    if market.get("comboEnabled") is False:
        return "ineligible"
    return "open"


def _leg_label(leg):
    who = str(leg.get("player/team") or leg.get("selection") or leg.get("team") or "Leg").strip()
    market = str(leg.get("market") or "").strip()
    side = str(leg.get("side") or "").strip()
    line = _num(leg.get("point"))
    line_s = "" if line is None else f" {line:g}"
    bits = [who]
    tail = " ".join(x for x in (market, side + line_s if side else "") if x).strip()
    if tail and tail.lower() not in who.lower():
        bits.append(tail)
    return " · ".join(bits)


def match_leg(leg, markets):
    """One slip leg -> {status, symbol, side, reason, label}."""
    leg = leg if isinstance(leg, dict) else {}
    label = _leg_label(leg)
    kind = leg_kind(leg)
    sport = str(leg.get("sport") or "").upper()
    found = []
    for market in markets or []:
        if not isinstance(market, dict):
            continue
        if not _sport_ok(market, sport):
            continue
        if not _type_ok(market, leg, kind):
            continue
        if not _line_ok(market, leg, kind):
            continue
        if not _who_ok(market, leg, kind):
            continue
        found.append(market)
    if not found:
        return {"status": "unmatched", "symbol": "", "side": "", "label": label,
                "reason": "Not listed on Polymarket US", "market": None}
    found.sort(key=lambda m: (
        0 if _eligibility(m) == "open" else 1,
        0 if m.get("comboEnabled") is True else 1,
        -(_num(m.get("volume")) or 0),
    ))
    best = found[0]
    symbol = market_symbol(best)
    state = _eligibility(best)
    side = choose_side(leg, best, kind)
    if not symbol:
        return {"status": "ineligible", "symbol": "", "side": "", "label": label,
                "reason": "Listed on Polymarket US without a tradable symbol",
                "market": best}
    if state == "closed":
        return {"status": "ineligible", "symbol": symbol, "side": side or "",
                "label": label, "reason": "Not combo-eligible on Polymarket US (market is closed)",
                "market": best}
    if state == "ineligible":
        return {"status": "ineligible", "symbol": symbol, "side": side or "",
                "label": label, "reason": "Not combo-eligible on Polymarket US",
                "market": best}
    if side not in ("SIDE_BUY", "SIDE_SELL"):
        return {"status": "ineligible", "symbol": symbol, "side": "", "label": label,
                "reason": "Not combo-eligible on Polymarket US (side didn't match)",
                "market": best}
    return {"status": "matched", "symbol": symbol, "side": side, "label": label,
            "reason": f"Matched {symbol} · {side}", "market": best}


def match_legs(legs, markets):
    """Match each leg. A repeated symbol after the first is not combo-eligible."""
    out = []
    seen = set()
    for leg in legs or []:
        hit = match_leg(leg, markets)
        if hit["status"] == "matched":
            if hit["symbol"] in seen:
                hit = dict(hit)
                hit["status"] = "ineligible"
                hit["reason"] = "Not combo-eligible on Polymarket US (same market as another leg)"
            else:
                seen.add(hit["symbol"])
        out.append(hit)
    return out


def mask_secret(value):
    text = value if isinstance(value, str) else ""
    if len(text) <= 4:
        return "—" if not text else "••••"
    return f"••••{text[-4:]}"


def parse_token(token, key_id=""):
    """Bearer token, or keyId:secret, or a secret plus a separate key id."""
    token = str(token or "").strip()
    key_id = str(key_id or "").strip()
    if key_id and token:
        return {"mode": "signed", "key_id": key_id, "secret": token, "token": ""}
    if not token:
        return {"mode": "none", "key_id": "", "secret": "", "token": ""}
    if ":" in token and not token.startswith("eyJ"):
        left, right = token.split(":", 1)
        left, right = left.strip(), right.strip()
        if left and right and " " not in left and " " not in right:
            return {"mode": "signed", "key_id": left, "secret": right, "token": ""}
    return {"mode": "bearer", "key_id": "", "secret": "", "token": token}


def resolve_credentials(env=None, secrets=None, session_token=None):
    """Session token wins, then POLYMARKET_US_API_KEY in env, then secrets.

    Nothing here is logged. An empty session value does not hide the env key.
    """
    env = os.environ if env is None else env
    session_token = str(session_token or "").strip()
    source = ""
    raw = ""
    if session_token:
        raw, source = session_token, "session"
    else:
        env_val = str((env or {}).get(ENV_KEY) or "").strip() if hasattr(env, "get") else ""
        if env_val:
            raw, source = env_val, "env"
        elif secrets is not None:
            try:
                secret_val = secrets.get(ENV_KEY, "") if hasattr(secrets, "get") else ""
            except Exception:
                secret_val = ""
            secret_val = str(secret_val or "").strip()
            if secret_val:
                raw, source = secret_val, "secrets"
    key_id = ""
    try:
        key_id = str((env or {}).get(ENV_KEY_ID) or "").strip()
    except Exception:
        key_id = ""
    if not key_id and secrets is not None:
        try:
            key_id = str(secrets.get(ENV_KEY_ID, "") or "").strip()
        except Exception:
            key_id = ""
    parsed = parse_token(raw, key_id if source else key_id)
    # A separate key id applies to the secret even when the token came from
    # session, as long as the token was not already a keyId:secret pair.
    if key_id and parsed.get("mode") == "bearer" and parsed.get("token"):
        parsed = parse_token(parsed["token"], key_id)
    parsed["source"] = source if parsed.get("mode") != "none" else ""
    return parsed


def _raw_secret(secret):
    pad = "=" * ((4 - len(secret) % 4) % 4)
    raw = base64.b64decode(secret + pad)
    if len(raw) < 32:
        raise ValueError("secret key is too short")
    return raw[:32]


def sign_headers(key_id, secret, method, path, now_ms=None):
    """Retail Ed25519 headers. Raises if the secret can't sign."""
    from cryptography.hazmat.primitives.asymmetric import ed25519
    stamp = str(int(now_ms if now_ms is not None else time.time() * 1000))
    message = f"{stamp}{method}{path}".encode()
    key = ed25519.Ed25519PrivateKey.from_private_bytes(_raw_secret(secret))
    signature = base64.b64encode(key.sign(message)).decode()
    return {
        "X-PM-Access-Key": key_id,
        "X-PM-Timestamp": stamp,
        "X-PM-Signature": signature,
        "Content-Type": "application/json",
    }


def auth_headers(creds, method, path, signer=None):
    creds = creds or {}
    if creds.get("mode") == "signed":
        signer = signer or sign_headers
        return signer(creds.get("key_id") or "", creds.get("secret") or "", method, path)
    token = creds.get("token") or ""
    if creds.get("mode") == "bearer" and token:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    return None


def _redact(text, creds):
    out = str(text or "")
    bits = [creds.get("token"), creds.get("secret"), creds.get("key_id")]
    for bit in bits:
        if bit and len(str(bit)) > 3:
            out = out.replace(str(bit), "••••")
    out = re.sub(r"(?i)bearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer ••••", out)
    out = re.sub(r"(?i)(api[_-]?key|secret|token|signature)(['\"]?\s*[:=]\s*['\"]?)[^\s,}'\"]+",
                 r"\1\2••••", out)
    return out


def _error_parts(response):
    data = {}
    try:
        data = response.json()
    except Exception:
        data = {}
    code, message = "", ""
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("status") or "")
            message = str(err.get("message") or "")
        elif isinstance(err, str):
            message = err
        code = code or str(data.get("code") or data.get("status") or "")
        message = message or str(data.get("message") or "")
    status = getattr(response, "status_code", 0) or 0
    upper = f"{code} {message}".upper()
    if code in ("3", "INVALID_ARGUMENT") or "INVALID_ARGUMENT" in upper or status == 400:
        if "RESOURCE_EXHAUSTED" not in upper and status != 429:
            code = "INVALID_ARGUMENT"
    if code in ("8", "RESOURCE_EXHAUSTED") or "RESOURCE_EXHAUSTED" in upper or status == 429:
        code = "RESOURCE_EXHAUSTED"
    return code, message


def plain_error(code, message):
    text = _norm(message)
    if code == "RESOURCE_EXHAUSTED" or "weekly" in text or "quota" in text or "limit reached" in text:
        return ("Polymarket US has hit its weekly limit for new combos. "
                "The limit resets Monday at 00:00 UTC. This combo was not created. "
                "Open the combo builder and add the legs yourself. Nothing was ordered.")
    if "already covered" in text:
        return ("Polymarket US rejected this combo because one leg is already covered "
                "by another (a spread that implies the moneyline, for example). "
                "Remove the extra leg and try again. Nothing was ordered.")
    if "cannot all settle" in text or "mutually" in text:
        return ("Polymarket US rejected this combo because the legs can't all win together. "
                "Nothing was ordered.")
    if "share symbol" in text or "duplicate" in text:
        return ("Polymarket US rejected this combo because two legs use the same market. "
                "Nothing was ordered.")
    if code == "INVALID_ARGUMENT":
        detail = str(message or "").strip()
        if detail and len(detail) < 180 and "key" not in detail.lower() and "token" not in detail.lower():
            return (f"Polymarket US rejected these legs ({detail}). "
                    "A combo needs 2–50 different open markets, and it refuses legs that "
                    "can't happen together. Nothing was ordered.")
        return ("Polymarket US rejected these legs. A combo needs 2–50 different open "
                "markets, and it refuses legs that can't happen together or that repeat "
                "a market. Nothing was ordered.")
    return "Polymarket US didn't create the combo. Nothing was ordered."


def combo_link(combo_id):
    cid = str(combo_id or "").strip()
    if cid and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,80}", cid):
        return f"{COMBOS_HOME}/{cid}"
    return COMBOS_HOME


def create_combo(matched, creds, post=None, timeout=20):
    """POST /v1/combos. Returns a result dict and does not raise for API errors."""
    import requests
    legs = []
    for hit in matched or []:
        symbol = str(hit.get("symbol") or "").strip()
        side = hit.get("side")
        if symbol and side in ("SIDE_BUY", "SIDE_SELL"):
            legs.append({"symbol": symbol, "side": side})
    if len(legs) < 2:
        return {"ok": False, "code": "INVALID_ARGUMENT", "combo": None,
                "message": plain_error("INVALID_ARGUMENT", "fewer than 2 legs")}
    if len(legs) > 50:
        legs = legs[:50]
    try:
        headers = auth_headers(creds, "POST", COMBOS_PATH)
    except Exception:
        return {"ok": False, "code": "", "combo": None,
                "message": ("The Polymarket US key couldn't be used to sign the request. "
                            "Check the key id and secret in Settings. Nothing was ordered.")}
    if not headers:
        return {"ok": False, "code": "", "combo": None,
                "message": fallback_message("no_key")}
    post = post or requests.post
    try:
        response = post(RETAIL_BASE + COMBOS_PATH, json={"legs": legs},
                        headers=headers, timeout=timeout)
    except Exception:
        return {"ok": False, "code": "", "combo": None,
                "message": ("Couldn't reach Polymarket US. Nothing was ordered. "
                            "You can still open the combo builder and add the legs by hand.")}
    code, message = _error_parts(response)
    status = getattr(response, "status_code", 0) or 0
    if status >= 400 or code in ("INVALID_ARGUMENT", "RESOURCE_EXHAUSTED"):
        safe = plain_error(code, _redact(message, creds))
        return {"ok": False, "code": code, "combo": None, "message": safe}
    try:
        data = response.json()
    except Exception:
        data = {}
    combo = data.get("combo") if isinstance(data, dict) else None
    if not isinstance(combo, dict):
        return {"ok": False, "code": code, "combo": None,
                "message": "Polymarket US didn't return a combo. Nothing was ordered."}
    cid = str(combo.get("id") or combo.get("symbol") or "").strip()
    return {
        "ok": True, "code": "", "combo": {
            "id": cid,
            "legs": combo.get("legs") if isinstance(combo.get("legs"), list) else legs,
            "state": str(combo.get("state") or ""),
            "tickSize": combo.get("tickSize"),
        },
        "message": (f"Combo {cid} is open on Polymarket US. Review it there before you trade. "
                    "This app only created the combo instrument and did not place an order."),
        "link": combo_link(cid),
    }


def fallback_message(reason):
    if reason == "need_two":
        return ("Fewer than two legs match an open Polymarket US market, so the combo "
                "was not sent. The status of each leg is listed below. Copy them and "
                "open the combo builder to add the ones Polymarket US lists.")
    return ("Add a Polymarket US API key in Settings to create this combo in one tap. "
            "POLYMARKET_US_API_KEY in the environment or Streamlit secrets also works. "
            "Until then, copy the legs below and open the combo builder. Nothing is ordered from here.")


def checklist(legs, matches):
    lines = ["Polymarket US combo legs", ""]
    rows = list(matches or [])
    if not rows:
        rows = [{"label": _leg_label(leg), "status": "unmatched",
                 "reason": "Not listed on Polymarket US"} for leg in legs or []]
    for i, hit in enumerate(rows, 1):
        if hit.get("status") == "matched":
            state = f"matched {hit.get('symbol')} {hit.get('side')}"
        else:
            state = hit.get("reason") or "Not listed on Polymarket US"
        lines.append(f"{i}. {hit.get('label') or 'Leg'} — {state}")
    lines.append("")
    lines.append(f"Open: {COMBOS_HOME}")
    return "\n".join(lines)


def plan(legs, markets, creds):
    matches = match_legs(legs, markets)
    matched = [m for m in matches if m["status"] == "matched"]
    has_key = (creds or {}).get("mode") in ("bearer", "signed")
    if not has_key:
        mode, reason = "fallback", "no_key"
    elif len(matched) < 2:
        mode, reason = "fallback", "need_two"
    else:
        mode, reason = "ready", ""
    return {"matches": matches, "matched": matched, "mode": mode, "reason": reason,
            "message": "" if mode == "ready" else fallback_message(reason),
            "link": COMBOS_HOME, "ok": False, "combo": None}


def submit(legs, markets, creds, post=None):
    """Match, then POST when 2+ legs match and a key is configured."""
    planned = plan(legs, markets, creds)
    if planned["mode"] != "ready":
        return planned
    try:
        outcome = create_combo(planned["matched"], creds, post=post)
    except Exception:
        outcome = {"ok": False, "combo": None, "code": "",
                   "message": "Polymarket US didn't create the combo. Nothing was ordered."}
    planned.update(outcome)
    planned["mode"] = "created" if outcome.get("ok") else "error"
    if not planned.get("link"):
        planned["link"] = combo_link((outcome.get("combo") or {}).get("id"))
    return planned


MARKET_PAGE_CAP = 800


def fetch_markets(get=None, timeout=8, page=100, pages=8, cap=MARKET_PAGE_CAP):
    """Public sports markets. No API key. Raises on transport errors.

    Pages past the old 200-market ceiling up to `cap`. When the catalog is
    still full at that cap (or at the last requested page), `truncated` is
    set so the slip can say some listings may be missing."""
    import requests
    get = get or requests.get
    out = []
    last_full = False
    truncated = False
    page = max(1, int(page or 100))
    pages = max(1, int(pages or 1))
    cap = max(1, int(cap or MARKET_PAGE_CAP))
    for page_no in range(pages):
        response = get(
            f"{GATEWAY_BASE}/v1/markets",
            params={
                "active": "true", "closed": "false", "categories": "sports",
                "limit": page, "offset": page_no * page,
            },
            timeout=timeout,
        )
        if getattr(response, "status_code", 200) >= 400:
            break
        data = response.json() if hasattr(response, "json") else {}
        batch = data.get("markets") if isinstance(data, dict) else None
        if not isinstance(batch, list) or not batch:
            last_full = False
            break
        out.extend(m for m in batch if isinstance(m, dict))
        last_full = len(batch) >= page
        if len(out) >= cap:
            truncated = True
            out = out[:cap]
            break
        if not last_full:
            break
    else:
        truncated = last_full
    fetch_markets.truncated = truncated
    return out


fetch_markets.truncated = False


def _esc(value):
    return (str(value or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def status_class(status):
    if status == "matched":
        return "ok"
    if status == "ineligible":
        return "wait"
    return "no"


def card_html(report, markets_note=""):
    """Midnight Pop card: per-leg status plus the fallback or combo result."""
    report = report or {}
    rows = []
    for hit in report.get("matches") or []:
        cls = status_class(hit.get("status"))
        detail = hit.get("reason") or "Not listed on Polymarket US"
        rows.append(
            f'<li class="{cls}"><span class="who">{_esc(hit.get("label"))}</span>'
            f'<span class="st">{_esc(detail)}</span></li>'
        )
    if not rows:
        rows.append('<li class="no"><span class="who">No legs yet</span>'
                    '<span class="st">Add at least two</span></li>')
    note = report.get("message") or ""
    combo = report.get("combo") if isinstance(report.get("combo"), dict) else None
    extra = ""
    if combo and combo.get("id"):
        tick = combo.get("tickSize")
        tick_s = f" · tick {tick}" if tick not in (None, "") else ""
        state = combo.get("state") or ""
        extra = (f'<div class="pm-combo-id"><b>{_esc(combo.get("id"))}</b>'
                 f'<span>{_esc(state)}{_esc(tick_s)}</span></div>')
    banner = f'<p class="pm-combo-note">{_esc(note)}</p>' if note else ""
    warn = f'<p class="pm-combo-note">{_esc(markets_note)}</p>' if markets_note else ""
    return (
        '<section class="pm-combo">'
        '<h3>Send to Polymarket Combo</h3>'
        '<p class="pm-combo-kicker">Creates the combo instrument only. You confirm any trade on Polymarket US.</p>'
        f'{warn}{banner}{extra}<ul>{"".join(rows)}</ul></section>'
    )


def bar_label(n):
    n = int(n or 0)
    word = "leg" if n == 1 else "legs"
    return f"Parlay slip ({n} {word}) →"
