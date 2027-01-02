"""Turn a typed bet or a bet-slip screenshot into legs the app can check.

Gemini reads the text or image and returns JSON. Without a Gemini key (or if it fails on text),
a simple parser handles lines like "LeBron James over 25.5 points -110" or "Celtics -3.5 -110".
"""
import json
import math
import re

import core
import quickadd

MARKETS = sorted({*core.MARKET_NAMES.values()})
SYN = quickadd.MARKET_SYN  # one synonym table, shared with quick-add


def norm_market(m):
    if not isinstance(m, str) or not m.strip():
        return None
    if m in MARKETS:
        return m
    k = " ".join(m.lower().split()).strip(".,")
    if k in SYN:
        return SYN[k]
    for name in MARKETS:
        if k == name.lower():
            return name
    # Longest synonym as a whole word/phrase only. Bare substring
    # matching turned any garbage containing "k"/"to"/"pr" into
    # Strikeouts/Turnovers/Pts+Reb, and "team total" into Game Total.
    return next((v for s, v in sorted(SYN.items(), key=lambda x: -len(x[0]))
                 if len(s) >= 3
                 and re.search(rf"\b{re.escape(s)}\b", k)), None)


def to_odds(x):
    if isinstance(x, bool):
        return None
    try:
        f = float(str(x).replace("+", "").replace("−", "-")
                  .replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or f != int(f):
        return None
    v = int(f)
    return v if 100 <= abs(v) <= 100000 else None


def _clean_name(x):
    if not isinstance(x, str):
        return None
    name = " ".join(x.split())[:80]
    return name or None


def _clean_line(x):
    if isinstance(x, bool) or x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and abs(f) <= 10000 else None


PROMPT = """Read this sports bet (it may be a sportsbook bet-slip screenshot or typed text).
Return JSON only: {{"legs": [...], "parlay_odds": american odds of the whole ticket as a number or null}}.
Each leg: {{"sport": one of {sports} or null, "player": player name or null, "team": team name or null,
"market": one of {markets} (Moneyline / Spread / Game Total for team bets),
"side": "Over" or "Under" for totals and props, the team name for Moneyline and Spread,
"line": number or null, "odds": american odds of this leg as a number or null}}.
Use full player names as written. Don't invent anything that isn't on the slip."""


# Phone screenshots are often 1290x2796 or bigger and several MB. A slip's smallest text (odds,
# lines) is still easy to read at 2000px on the long side, so the photo is shrunk to that and
# re-saved as JPEG before it's sent: a smaller upload and fewer image tokens to read.
MAX_SIDE = 2000


def shrink(image, mime="image/png", max_side=MAX_SIDE):
    """(bytes, mime) to send. Shrinks big photos, keeps the original when it can't help."""
    if not image:
        return image, mime
    try:
        import io
        from PIL import Image, ImageOps
        im = Image.open(io.BytesIO(image))
        im = ImageOps.exif_transpose(im)
        has_transparency = ("A" in im.getbands()
                            and im.getchannel("A").getextrema()[0] < 255)
        if max(im.size) <= max_side and len(image) <= 1_500_000 and not has_transparency:
            return image, mime
        im.thumbnail((max_side, max_side), Image.LANCZOS)
        if im.mode not in ("RGB", "L"):
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").split()[-1])
            im = bg
        out = io.BytesIO()
        im.save(out, "JPEG", quality=88)
        data = out.getvalue()
        # Transparent inputs must be flattened even when JPEG is larger;
        # returning the original would preserve alpha and can render black.
        return (data, "image/jpeg") if has_transparency or len(data) < len(image) else (image, mime)
    except Exception:
        return image, mime


def _think_options(model):
    """Thinking settings to try, fastest first. Reading a slip needs no reasoning, and thinking
    was most of the wait. Gemini 2.x Flash turns it off with a 0 budget; Gemini 3 and newer
    Flash can only go down to "minimal" (then "low"). None = the model's default, the fallback."""
    from google.genai import types
    v = re.search(r"gemini-(\d+)", model or "")
    lv = [types.ThinkingConfig(thinking_level="minimal"), types.ThinkingConfig(thinking_level="low")]
    b0 = [types.ThinkingConfig(thinking_budget=0)]
    if v and int(v.group(1)) <= 2:
        return b0 + [None]
    if v:
        return lv + [None]
    return lv + b0 + [None]          # an alias like gemini-flash-latest: version unknown


_WORKED = {"model": None, "think": {}}   # what read the last slip, so the next one goes straight there
_READS = {}                             # finished reads by content hash (re-press is instant)


def ai_parse(text=None, image=None, mime="image/png"):
    import hashlib
    from google import genai
    from google.genai import types
    image, mime = shrink(image, mime)
    key = hashlib.sha256((image or b"") + b"|" + (text or "").encode()).hexdigest()
    if key in _READS:
        return _READS[key]
    client = genai.Client(api_key=core.GEMINI_KEY)
    prompt = PROMPT.format(sports=list(core.SPORTS), markets=MARKETS)
    parts = []
    if image:
        parts.append(types.Part.from_bytes(data=image, mime_type=mime))
    parts.append(prompt + (f"\n\nBET:\n{text}" if text else ""))
    err = None
    models = core.gemini_models(client)
    if _WORKED["model"] in models:
        models = [_WORKED["model"]] + [m for m in models if m != _WORKED["model"]]
    for m in models:
        opts = _think_options(m)
        if m in _WORKED["think"]:
            opts = [_WORKED["think"][m]] + [o for o in opts if o is not _WORKED["think"][m]]
        for tc in opts:
            cfg = types.GenerateContentConfig(response_mime_type="application/json", thinking_config=tc)
            try:
                resp = client.models.generate_content(model=m, contents=parts, config=cfg)
                out = clean(json.loads(resp.text))
            except Exception as e:
                err = e
                if tc is not None and _bad_setting(e):
                    continue          # this model won't take that thinking setting: try the next one
                break                 # anything else (retired model, quota, bad JSON): next model
            _WORKED["model"], _WORKED["think"][m] = m, tc
            if len(_READS) > 50:
                _READS.clear()
            _READS[key] = out
            return out
    raise err


def _bad_setting(e):
    t = str(e).lower()
    return "thinking" in t or "invalid_argument" in t or "400" in t


def clean(data):
    """Gemini JSON -> legs the app can trust. Every field is type-
    checked: a non-string market/sport used to crash the whole parse,
    and dict/list player names, inf lines, and billion-to-one odds
    flowed straight into board matching and parlay math."""
    legs, seen = [], set()
    raw = data.get("legs") if isinstance(data, dict) else None
    for x in raw[:100] if isinstance(raw, list) else []:
        if not isinstance(x, dict):
            continue  # Gemini occasionally returns strings/nulls here
        mk = norm_market(x.get("market"))
        if not mk:
            continue
        side = " ".join(x["side"].split())[:80] \
            if isinstance(x.get("side"), str) else ""
        if side.lower() in ("over", "o"):
            side = "Over"
        elif side.lower() in ("under", "u"):
            side = "Under"
        leg = {"sport": x.get("sport") if isinstance(x.get("sport"), str)
               and x.get("sport") in core.SPORTS else None,
               "player": _clean_name(x.get("player")),
               "team": _clean_name(x.get("team")), "market": mk,
               "side": side, "line": _clean_line(x.get("line")),
               "odds": to_odds(x.get("odds"))}
        key = (leg["player"], leg["team"], mk, side, leg["line"],
               leg["odds"])
        if key in seen or len(legs) >= 30:
            continue  # duplicate leg would double-count in a parlay
        seen.add(key)
        legs.append(leg)
    parlay = to_odds(data.get("parlay_odds")) if isinstance(data, dict) \
        else None
    return {"legs": legs, "parlay_odds": parlay}


ODDS = r"([+\-−]\d{3,6})"
PROP_RE = re.compile(rf"^(?P<who>.+?)\s+(?P<side>over|under|o|u)\s*(?P<line>\d+(?:\.\d+)?)\s+(?P<mk>[a-z0-9+ \-]+?)"
                     rf"(?:\s+{ODDS})?$", re.I)
PROP_RE2 = re.compile(rf"^(?P<who>.+?)\s+(?P<line>\d+(?:\.\d+)?)\+?\s+(?P<mk>[a-z0-9+ \-]+?)(?:\s+{ODDS})?$", re.I)
ML_RE = re.compile(rf"^(?P<team>.+?)\s+(?:ml|moneyline|to win)(?:\s+{ODDS})?$", re.I)
SPREAD_RE = re.compile(rf"^(?P<team>.+?)\s+(?P<line>[+\-−]\d+(?:\.\d+)?)(?:\s+{ODDS})?$", re.I)


def text_parse(text):
    """One bet per line (or separated by commas / semicolons)."""
    legs, seen = [], set()
    if not isinstance(text, str):
        return {"legs": [], "parlay_odds": None}
    for raw in re.split(r"[\n;,]+", text[:20000]):
        t = raw.strip().strip("-•* ").replace("−", "-")
        if not t:
            continue
        m = PROP_RE.match(t)
        if m and norm_market(m["mk"]):
            side = "Over" if m["side"].lower() in ("over", "o") else "Under"
            legs.append({"sport": None, "player": m["who"].strip(), "team": None, "market": norm_market(m["mk"]),
                         "side": side, "line": float(m["line"]), "odds": to_odds(m.group(5))})
            continue
        m = PROP_RE2.match(t)  # "Jokic 10+ rebounds" = over 9.5
        if m and norm_market(m["mk"]):
            ln = float(m["line"])
            legs.append({"sport": None, "player": m["who"].strip(), "team": None, "market": norm_market(m["mk"]),
                         "side": "Over", "line": ln - 0.5 if ln == int(ln) else ln, "odds": to_odds(m.group(4))})
            continue
        m = ML_RE.match(t)
        if m:
            legs.append({"sport": None, "player": None, "team": m["team"].strip(), "market": "Moneyline",
                         "side": m["team"].strip(), "line": None, "odds": to_odds(m.group(2))})
            continue
        m = SPREAD_RE.match(t)
        if m and re.search(r"[A-Za-z]", m["team"]):
            line = float(m["line"].replace("−", "-"))
            if abs(line) >= 100:
                # "Celtics -150" is a moneyline price, not a -150
                # spread; it used to parse as the latter.
                legs.append({"sport": None, "player": None,
                             "team": m["team"].strip(),
                             "market": "Moneyline",
                             "side": m["team"].strip(), "line": None,
                             "odds": to_odds(m["line"])})
            else:
                legs.append({"sport": None, "player": None,
                             "team": m["team"].strip(),
                             "market": "Spread",
                             "side": m["team"].strip(), "line": line,
                             "odds": to_odds(m.group(3))})
    out = []
    for leg in legs:
        key = (leg["player"], leg["team"], leg["market"], leg["side"],
               leg["line"], leg["odds"])
        if key not in seen and len(out) < 30:
            seen.add(key)
            out.append(leg)
    return {"legs": out, "parlay_odds": None}


def parse(text=None, image=None, mime="image/png"):
    """Returns ({"legs": [...], "parlay_odds": n}, note)."""
    if core.GEMINI_KEY:
        try:
            return ai_parse(text, image, mime), ""
        except Exception as e:
            if image and not text:
                return {"legs": [], "parlay_odds": None}, f"Couldn't read the slip ({e})."
    elif image and not text:
        return {"legs": [], "parlay_odds": None}, "Reading slip photos needs a Gemini key (Settings)."
    return text_parse(text), ""
