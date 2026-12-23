"""Quick-add paste parsing, saved views, and favorites (pin players/teams).

Pure logic, no Streamlit/Supabase imports. Saved views and favorites live
in the existing props_settings table (keys "saved_views" / "favorites",
JSON) via core.setting()/core.save_setting() — no new table needed.

The paste parser is deliberately offline and tolerant: it reads the
shapes sportsbooks and this app's own Copy slip produce, and returns
anything it could not read in "unparsed" instead of silently dropping
it, so the confirm step can show Justin exactly what was understood.
"""
import json
import math
import re

VIEWS_SETTING_KEY = "saved_views"
FAVORITES_SETTING_KEY = "favorites"

# Words people paste -> the app's market names (core.MARKET_NAMES values).
MARKET_SYN = {
    "pts": "Points", "points": "Points", "point": "Points",
    "reb": "Rebounds", "rebs": "Rebounds", "rebounds": "Rebounds",
    "boards": "Rebounds",
    "ast": "Assists", "asts": "Assists", "assists": "Assists",
    "3pm": "3PM", "threes": "3PM", "3s": "3PM", "3-pointers": "3PM",
    "three pointers": "3PM", "made threes": "3PM",
    "pra": "Pts+Reb+Ast", "pts+reb+ast": "Pts+Reb+Ast",
    "points rebounds assists": "Pts+Reb+Ast",
    "pr": "Pts+Reb", "pts+reb": "Pts+Reb",
    "pa": "Pts+Ast", "pts+ast": "Pts+Ast",
    "ra": "Reb+Ast", "reb+ast": "Reb+Ast",
    "blocks": "Blocks", "blk": "Blocks", "steals": "Steals", "stl": "Steals",
    "turnovers": "Turnovers", "to": "Turnovers",
    "sog": "Shots on Goal", "shots": "Shots on Goal",
    "shots on goal": "Shots on Goal",
    "goals": "Goals", "saves": "Saves", "blocked shots": "Blocked Shots",
    "ppp": "PP Points", "pp points": "PP Points",
    "pass yds": "Pass Yds", "passing yards": "Pass Yds",
    "pass yards": "Pass Yds", "passing yds": "Pass Yds",
    "rush yds": "Rush Yds", "rushing yards": "Rush Yds",
    "rush yards": "Rush Yds", "rushing yds": "Rush Yds",
    "rec yds": "Rec Yds", "receiving yards": "Rec Yds",
    "rec yards": "Rec Yds", "receiving yds": "Rec Yds",
    "receptions": "Receptions", "catches": "Receptions",
    "rush+rec yds": "Rush+Rec Yds", "rush/rec yds": "Rush+Rec Yds",
    "pass tds": "Pass TDs", "passing tds": "Pass TDs",
    "pass td": "Pass TDs", "completions": "Completions",
    "anytime td": "Anytime TD", "anytime touchdown": "Anytime TD",
    "td scorer": "Anytime TD",
    "hits": "Hits", "total bases": "Total Bases", "tb": "Total Bases",
    "strikeouts": "Strikeouts", "ks": "Strikeouts", "k": "Strikeouts",
    "team total": "Team Total",
    "game total": "Game Total", "total": "Game Total",
}
MARKET_NAMES = sorted(set(MARKET_SYN.values()) |
                      {"Moneyline", "Spread", "Game Total", "Team Total"})


def norm_market(text):
    if not text:
        return None
    t = " ".join(str(text).lower().strip().strip(".,").split())
    if t in MARKET_SYN:
        return MARKET_SYN[t]
    for name in MARKET_NAMES:
        if t == name.lower():
            return name
    # Longest synonym contained in the text ("player points" -> Points),
    # but never let a 1-2 letter synonym match inside another word.
    for syn in sorted(MARKET_SYN, key=len, reverse=True):
        if len(syn) >= 3 and re.search(rf"\b{re.escape(syn)}\b", t):
            return MARKET_SYN[syn]
    return None


def _odds(x):
    try:
        v = int(str(x).replace("+", "").replace("−", "-").strip())
    except (TypeError, ValueError):
        return None
    return v if 100 <= abs(v) <= 100000 else None


def _clean_line(raw):
    t = str(raw or "").replace("−", "-").replace("–", "-").strip()
    t = re.sub(r"^[•\-*·>]+\s*", "", t)          # bullets
    t = re.sub(r"^\d{1,2}[.)]\s*", "", t)        # "1. " numbering
    t = re.sub(r"\s+", " ", t).strip(" ,")
    return t


_ODDS_TAIL = re.compile(r"\(?([+-]\d{3,6})\)?\s*$")
_STAKE_RE = re.compile(r"(?:stake|bet|wager)\s*:?\s*\$?\s*([\d,]+(?:\.\d{1,2})?)", re.I)
_TO_WIN_RE = re.compile(r"\$\s*([\d,]+(?:\.\d{1,2})?)\s*(?:to win|wins?|pays)\b", re.I)
# "$25 to win $140": the first amount IS the stake (the second is the
# payout). A lone "$20 to win" has no second amount and stays furniture.
_STAKE_TO_WIN_RE = re.compile(
    r"^\$\s*([\d,]+(?:\.\d{1,2})?)\s+to win\s+\$\s*[\d,]+(?:\.\d{1,2})?$", re.I)
_TOTAL_ODDS_RE = re.compile(
    r"(?:total odds|parlay odds|combined odds|odds)\s*:?\s*([+-]\d{3,6})", re.I)
_SKIP_RE = re.compile(
    r"^(\d+-leg parlay|single bet|app chance|potential payout|payout|"
    r"to win|total payout|placed|bet id|ticket|sgp|same game parlay)\b", re.I)


def _strip_tail(t):
    """Drop a Copy-slip tail: ' — -110 · FanDuel · LAL @ BOS' -> odds + head."""
    odds = None
    if " — " in t or " - " in t:
        head, _, tail = t.partition(" — ") if " — " in t else t.partition(" - ")
        m = re.match(r"\(?([+-]\d{3,5})\)?\b", tail.strip())
        if m:  # tail starts with odds: it is book/game info, not the leg
            return head.strip(), _odds(m.group(1))
    return t, odds


def _leg(player=None, team=None, market=None, side="", line=None, odds=None):
    return {"sport": None, "player": player, "team": team, "market": market,
            "side": side, "line": line, "odds": odds}


def _parse_leg(t):
    """One cleaned line -> leg dict or None."""
    t, tail_odds = _strip_tail(t)
    odds = tail_odds
    if re.search(r"[+-]0+\s*$", t):
        return None  # "... -0" is not odds; show it as unread, don't
        # invent a spread leg out of the line before it
    m = _ODDS_TAIL.search(t)
    if m:
        # Trailing American odds ("... points -110", "Celtics -3.5 -110",
        # "Chiefs +3.5 (-105)"). A bare "Celtics -150" strips to the team
        # name and is read as a moneyline below.
        odds = odds or _odds(m.group(1))
        t = t[:m.start()].strip(" ,()")
    if not t:
        return None
    low = t.lower()

    # Game total: "Over 224.5", "Lakers/Celtics over 224.5 total",
    # "Game Total Over 224.5".
    m = re.match(r"^(?:(.+?)\s+)?(?:game\s+)?total\s+(over|under|o|u)\s*"
                 r"(\d+(?:\.\d+)?)$", low)
    if not m:
        m = re.match(r"^(over|under)\s+(\d+(?:\.\d+)?)(?:\s+(?:total|points))?$", low)
        if m:
            side = "Over" if m.group(1) == "over" else "Under"
            return _leg(market="Game Total", side=side,
                        line=float(m.group(2)), odds=odds)
    if m:
        side = "Over" if m.group(2) in ("over", "o") else "Under"
        return _leg(team=(m.group(1) or "").strip().title() or None,
                    market="Game Total", side=side,
                    line=float(m.group(3)), odds=odds)

    # Copy-slip shape: "LeBron James Points Over 25.5" (market before side),
    # also "Celtics Spread -3.5" / "Celtics Moneyline".
    for name in sorted(MARKET_NAMES, key=len, reverse=True):
        idx = low.rfind(" " + name.lower())
        if idx <= 0:
            continue
        who, rest = t[:idx].strip(), t[idx + 1 + len(name):].strip()
        if name in ("Moneyline",):
            if not rest or rest.lower() == who.lower():
                return _leg(team=who, market=name, side=who, odds=odds)
            continue
        if name == "Spread":
            m = re.match(r"^(?:(.+?)\s+)?([+-]\d+(?:\.\d+)?)$", rest)
            if m:
                return _leg(team=who, market=name, side=who,
                            line=float(m.group(2)), odds=odds)
            continue
        m = re.match(r"^(over|under|o|u)\s*(\d+(?:\.\d+)?)$", rest, re.I)
        if m:
            side = "Over" if m.group(1).lower() in ("over", "o") else "Under"
            if name in ("Game Total", "Team Total"):
                return _leg(team=who, market=name, side=side,
                            line=float(m.group(2)), odds=odds)
            return _leg(player=who, market=name, side=side,
                        line=float(m.group(2)), odds=odds)
        m = re.match(r"^(\d+(?:\.\d+)?)\+?$", rest)
        if m and name == "Anytime TD":
            return _leg(player=who, market=name, side="Yes",
                        line=float(m.group(1)), odds=odds)

    # "Lakers/Celtics over 224.5", "Lakers vs Celtics under 224.5 total"
    m = re.match(r"^(.+?(?:/| vs\.? | @ ).+?)\s+(over|under)\s+"
                 r"(\d+(?:\.\d+)?)(?:\s+(?:total|points))?$", t, re.I)
    if m:
        side = "Over" if m.group(2).lower() == "over" else "Under"
        return _leg(team=m.group(1).strip(), market="Game Total", side=side,
                    line=float(m.group(3)), odds=odds)

    # "LeBron James over 25.5 points", "Jokic o9.5 rebounds",
    # "Tatum 25+ points" (= over 24.5), "Mahomes anytime TD".
    m = re.match(r"^(.+?)\s+(over|under|o|u)\s*(\d+(?:\.\d+)?)\s+(.+)$", t, re.I)
    if m and norm_market(m.group(4)):
        side = "Over" if m.group(2).lower() in ("over", "o") else "Under"
        mk = norm_market(m.group(4))
        if mk in ("Game Total", "Team Total"):
            return _leg(team=m.group(1).strip(), market=mk, side=side,
                        line=float(m.group(3)), odds=odds)
        return _leg(player=m.group(1).strip(), market=mk, side=side,
                    line=float(m.group(3)), odds=odds)
    m = re.match(r"^(.+?)\s+(\d+(?:\.\d+)?)\+\s+(.+)$", t)
    if m and norm_market(m.group(3)) and float(m.group(2)) > 0:
        ln = float(m.group(2))
        return _leg(player=m.group(1).strip(), market=norm_market(m.group(3)),
                    side="Over", line=ln - 0.5 if ln == int(ln) else ln,
                    odds=odds)
    m = re.match(r"^(.+?)\s+(anytime\s+(?:td|touchdown)|td\s+scorer)$", t, re.I)
    if m:
        return _leg(player=m.group(1).strip(), market="Anytime TD",
                    side="Yes", line=0.5, odds=odds)

    # Team bets: "Celtics ML", "Celtics moneyline", "Celtics to win",
    # "Celtics -3.5", "Celtics +3.5".
    m = re.match(r"^(.+?)\s+(?:ml|moneyline|to win)$", t, re.I)
    if m and re.search(r"[A-Za-z]", m.group(1)):
        team = m.group(1).strip()
        return _leg(team=team, market="Moneyline", side=team, odds=odds)
    m = re.match(r"^(.+?)\s+([+-]\d+(?:\.\d+)?)$", t)
    if m and abs(float(m.group(2))) < 100 \
            and re.search(r"[A-Za-z]", m.group(1)) \
            and not re.search(r"[+-]\d", m.group(1)):
        team = m.group(1).strip()
        return _leg(team=team, market="Spread", side=team,
                    line=float(m.group(2)), odds=odds)
    if odds and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .']+", t) \
            and re.search(r"[A-Za-z]", t):
        # "Celtics -150" with the odds already stripped: a moneyline.
        return _leg(team=t, market="Moneyline", side=t, odds=odds)
    return None


def parse_paste(text):
    """Pasted slip text -> {legs, parlay_odds, stake, unparsed}.

    One leg per line (semicolons also split). Stake / total-odds lines
    are picked up wherever they appear. Lines that look like slip
    furniture (headers, payout, bet id) are skipped; anything else
    unreadable lands in "unparsed" so nothing vanishes silently.
    """
    legs, unparsed = [], []
    parlay_odds, stake = None, None
    # A pasted slip is a few lines; cap the work so a huge paste (or a
    # whole web page) can't turn into thousands of board matches.
    text = str(text or "")[:20000]
    for raw in re.split(r"[\n;]+", text):
        t = _clean_line(raw)
        if not t:
            continue
        m = _TOTAL_ODDS_RE.search(t)
        if m and not _parse_leg(t):
            parlay_odds = parlay_odds or _odds(m.group(1))
            continue
        m = _STAKE_RE.search(t) or _STAKE_TO_WIN_RE.match(t)
        if m and not _parse_leg(t):
            try:
                amt = float(m.group(1).replace(",", ""))
            except ValueError:
                amt = None
            if amt == 0:
                pass  # "$0 stake" furniture; a later real stake wins
            elif amt is not None and 0 < amt <= 1000000:
                stake = stake if stake is not None else amt
            elif amt is not None:
                unparsed.append(t)  # absurd stake: show it, don't use it
            continue
        if _SKIP_RE.match(t) or (_TO_WIN_RE.search(t)
                                 and not _parse_leg(t)):
            # Slip furniture. A "to win" amount is the payout, NOT
            # the stake -- storing it as stake corrupts ticket P&L.
            continue
        leg = _parse_leg(t)
        if leg:
            # Exact duplicate legs (double paste) would double-count
            # the same bet in the parlay/ticket; keep one. Cap the
            # count too -- no real slip has 30+ legs.
            key = (leg.get("player"), leg.get("team"), leg.get("market"),
                   leg.get("side"), leg.get("line"), leg.get("odds"))
            if key in {(l.get("player"), l.get("team"), l.get("market"),
                        l.get("side"), l.get("line"), l.get("odds"))
                       for l in legs}:
                continue
            if len(legs) >= 30:
                unparsed.append(t[:120])
                continue
            legs.append(leg)
        elif re.fullmatch(r"[+-]\d{3,6}", t):
            parlay_odds = parlay_odds or _odds(t)
        else:
            unparsed.append(t[:200])
    return {"legs": legs, "parlay_odds": parlay_odds, "stake": stake,
            "unparsed": unparsed[:30]}


def leg_label(leg):
    leg = leg if isinstance(leg, dict) else {}
    who = str(leg.get("player") or leg.get("team") or "")[:80]
    mk = str(leg.get("market") or "")[:40]
    side = str(leg.get("side") or "")[:80]
    bits = [who, mk]
    if mk not in ("Moneyline",) and side and side != who:
        bits.append(side)
    try:
        line = float(leg.get("line"))
        if math.isfinite(line):
            bits.append(f"{line:+g}" if mk == "Spread" else f"{line:g}")
    except (TypeError, ValueError):
        pass
    label = " ".join(b for b in bits if b)
    odds = _odds(leg.get("odds"))
    if odds:
        label += f" ({odds:+d})"
    return label or "Bet"


# ---------- favorites (pin players / teams) ----------

def _name_key(name):
    # Fold accents first: "Luka Dončić" keyed "luka doni" and never matched
    # a board's "Luka Doncic" (Dec 23 2026 review).
    import unicodedata
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9 ]", "", s.lower()).split())


def parse_favorites(raw):
    """Settings JSON string / dict / None -> {players: [...], teams: [...]}."""
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    out = {"players": [], "teams": []}
    if isinstance(data, dict):
        for kind in out:
            seen = set()
            names = data.get(kind)
            # A corrupted string here used to pin one favorite per
            # letter ("LeBron" -> L, e, B, r...); a number crashed.
            if not isinstance(names, (list, tuple)):
                continue
            for name in names[:200]:
                if not isinstance(name, str):
                    continue
                name = " ".join(name.split())[:60]
                if name and _name_key(name) not in seen:
                    seen.add(_name_key(name))
                    out[kind].append(name)
            out[kind] = out[kind][:50]
    return out


def favorites_json(favs):
    return json.dumps(parse_favorites(favs))


def toggle_favorite(favs, kind, name):
    """(new_favs, now_pinned). kind is "players" or "teams"."""
    favs = parse_favorites(favs)
    if kind not in favs or not str(name or "").strip():
        return favs, False
    key = _name_key(name)
    if any(_name_key(n) == key for n in favs[kind]):
        favs[kind] = [n for n in favs[kind] if _name_key(n) != key]
        return favs, False
    favs[kind].append(" ".join(str(name).split())[:60])
    return parse_favorites(favs), True


def is_favorite(row, favs):
    """Row matches a pinned player (selection) or team (either side)."""
    if not isinstance(row, dict):
        return False
    favs = parse_favorites(favs)
    if not (favs["players"] or favs["teams"]):
        return False
    sel = _name_key((row or {}).get("selection") or
                    (row or {}).get("player/team") or "")
    if sel and any(_name_key(n) == sel for n in favs["players"]):
        return True
    teams = {_name_key((row or {}).get(k)) for k in
             ("team", "home", "away", "home_team", "away_team", "side")}
    teams.discard("")
    # Team pins match the full name or its last word ("Celtics" pin
    # matches "Boston Celtics" rows and vice versa).
    for n in favs["teams"]:
        k = _name_key(n)
        if k in teams or any(t.split()[-1:] == k.split()[-1:] and
                             (k in t or t in k) for t in teams):
            return True
    return False


def favorites_first(rows, favs):
    """Stable partition: pinned rows first, original order kept inside."""
    rows = list(rows) if isinstance(rows, (list, tuple)) else []
    if not (parse_favorites(favs)["players"] or
            parse_favorites(favs)["teams"]):
        return rows
    return ([r for r in rows if is_favorite(r, favs)] +
            [r for r in rows if not is_favorite(r, favs)])


# ---------- saved views (named filter presets) ----------

# ui_prefs keys a view captures. Anything else in ui_prefs (your_book,
# density is included, alert prefs live elsewhere) is left alone.
VIEW_KEYS = ("sport", "profile", "min_prob", "h2h_min", "markets", "alts",
             "sharp", "exchanges", "stale_min", "density")


def _clean_view_settings(settings):
    out = {}
    if not isinstance(settings, dict):
        return out
    for k in VIEW_KEYS:
        if k not in settings:
            continue
        v = settings[k]
        if k in ("sport", "profile", "density"):
            if isinstance(v, str) and v:
                out[k] = v[:30]
        elif k in ("alts", "sharp", "exchanges"):
            out[k] = bool(v)
        elif k == "markets":
            if isinstance(v, dict):
                out[k] = {str(mk)[:40]: [x[:60] for x in mv
                                         if isinstance(x, str)][:30]
                          for mk, mv in list(v.items())[:30]
                          if isinstance(mv, list)}
        else:  # numeric sliders, clamped to the slider ranges in
            # app.py -- an out-of-range stored value crashes the
            # Streamlit slider when the view is applied.
            if isinstance(v, bool):
                continue
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if math.isfinite(f):
                lo, hi = {"min_prob": (50, 85), "h2h_min": (0.40, 0.70),
                          "stale_min": (5, 120)}.get(k, (None, None))
                out[k] = min(max(f, lo), hi) if lo is not None else f
    return out


def parse_views(raw):
    """Settings JSON string / list / None -> [{name, settings}, ...]."""
    data = raw
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    out, seen = [], set()
    if isinstance(data, list):
        for v in data[:100]:
            if not isinstance(v, dict):
                continue
            name = " ".join(str(v.get("name") or "").split())[:40]
            settings = _clean_view_settings(v.get("settings"))
            if name and settings and name.lower() not in seen:
                seen.add(name.lower())
                out.append({"name": name, "settings": settings})
    return out[:20]


def views_json(views):
    return json.dumps(parse_views(views))


def upsert_view(views, name, settings):
    """Save (or overwrite, same name) a view. Returns the new list."""
    name = " ".join(str(name or "").split())[:40]
    settings = _clean_view_settings(settings)
    views = [v for v in parse_views(views) if v["name"].lower() != name.lower()]
    if name and settings:
        views.append({"name": name, "settings": settings})
    return parse_views(views)


def delete_view(views, name):
    return [v for v in parse_views(views)
            if v["name"].lower() != str(name or "").strip().lower()]


def view_settings(prefs):
    """Snapshot the view-relevant slice of ui_prefs."""
    return _clean_view_settings(prefs or {})
