"""Hit rate at a movable prop line, from a game's simulation.

Exact when the caller has the per-trial values or the integer histogram of
those trials (points, assists, rebounds, and threes are whole numbers, so a
half-point line reads the histogram exactly). When a view only saved the sim
summary — median, mean, a posted hit rate — the curve is a normal fitted to
that summary and labeled as such. With no sim at all, the quote says so and
does not invent a percentage.

Over chance leaves pushes out, the same way the simulator scores a line:
hits / (hits + misses). A lower line is never a worse over than a higher one.
"""
import math


STATS = (
    {"id": "points", "label": "Points",
     "markets": ("points",),
     "keys": ("pts", "hpts", "points")},
    {"id": "assists", "label": "Assists",
     "markets": ("assists",),
     "keys": ("ast", "ha", "assists")},
    {"id": "rebounds", "label": "Rebounds",
     "markets": ("rebounds",),
     "keys": ("reb", "rebounds")},
    {"id": "threes", "label": "Threes",
     "markets": ("threes", "3pm", "3-pointers", "3-pointer", "fg3m"),
     "keys": ("fg3m", "threes", "three_point_field_goals_made")},
)

NFL_STATS = (
    {"id": "receptions", "label": "Receptions",
     "markets": ("receptions",), "keys": ("rec",)},
    {"id": "rec_yds", "label": "Rec yds",
     "markets": ("rec yds", "receiving yards"), "keys": ("recyds",)},
    {"id": "rush_yds", "label": "Rush yds",
     "markets": ("rush yds", "rushing yards"), "keys": ("ryds",)},
    {"id": "pass_yds", "label": "Pass yds",
     "markets": ("pass yds", "passing yards"), "keys": ("pyds",)},
)
# Drawn only when the book posts them for the player.
NBA_MORE = (
    {"id": "pra", "label": "Pts+Reb+Ast", "markets": ("pts+reb+ast",), "keys": ("pts+reb+ast",)},
    {"id": "pr", "label": "Pts+Reb", "markets": ("pts+reb",), "keys": ("pts+reb",)},
    {"id": "pa", "label": "Pts+Ast", "markets": ("pts+ast",), "keys": ("pts+ast",)},
    {"id": "ra", "label": "Reb+Ast", "markets": ("reb+ast",), "keys": ("reb+ast",)},
    {"id": "steals", "label": "Steals", "markets": ("steals",), "keys": ("stl",)},
    {"id": "blocks", "label": "Blocks", "markets": ("blocks",), "keys": ("blk",)},
    {"id": "turnovers", "label": "Turnovers", "markets": ("turnovers",), "keys": ("tov",)},
)
NHL_MORE = (
    {"id": "shots", "label": "Shots", "markets": ("shots on goal",), "keys": ("hsog",)},
    {"id": "goals", "label": "Goals", "markets": ("goals",), "keys": ("hg",)},
    {"id": "saves", "label": "Saves", "markets": ("saves",), "keys": ("hsv",)},
    {"id": "blocked_shots", "label": "Blocked shots", "markets": ("blocked shots",), "keys": ("hblk",)},
)
NFL_MORE = (
    {"id": "rush_rec_yds", "label": "Rush+rec yds", "markets": ("rush+rec yds",), "keys": ("ryds+recyds",)},
    {"id": "touchdowns", "label": "TDs", "markets": ("anytime td",), "keys": ("td",)},
    {"id": "pass_tds", "label": "Pass TDs", "markets": ("pass tds",), "keys": ("ptd",)},
    {"id": "completions", "label": "Completions", "markets": ("completions",), "keys": ("cmp",)},
)
ALL_STATS = STATS + NFL_STATS + NBA_MORE + NHL_MORE + NFL_MORE
# Yards move a full yard at a time and cover a wider range.
_YARDS = ("rec_yds", "rush_yds", "pass_yds", "rush_rec_yds")
# Below this average the stat is not part of the player's game (a receiver's
# passing yards), so it gets no chip.
_MIN_MEAN = {"receptions": 0.3, "rec_yds": 3.0, "rush_yds": 3.0, "pass_yds": 20.0}

# A usable slider when nothing has been simulated yet.
_SPAN = {
    "points": (0.5, 45.5, 24.5),
    "assists": (0.5, 15.5, 5.5),
    "rebounds": (0.5, 18.5, 7.5),
    "threes": (0.5, 8.5, 2.5),
    "receptions": (0.5, 12.5, 4.5),
    "rec_yds": (0.5, 120.5, 45.5),
    "rush_yds": (0.5, 120.5, 45.5),
    "pass_yds": (100.5, 350.5, 225.5),
}


# How wide the calibrated chance spreads around the posted line, as a multiple
# of the square root of the sim median. Fit on half of one day's NBA and NHL
# slates in the full-roster sim (Dec 22 2026) and checked on the other half:
# the estimate landed 1.7 points from the real run on average (was 6.6).
# The NFL four were fit the same way on 32 games: 0.9 to 1.5 points off.
_SPREAD = {"points": 2.9, "assists": 1.4, "rebounds": 1.6, "threes": 1.4,
           "receptions": 2.2, "rec_yds": 9.3, "rush_yds": 8.6, "pass_yds": 7.9,
           # These landed 0.2 to 2.3 points off.
           "pra": 2.9, "pr": 2.7, "pa": 2.9, "ra": 1.6, "steals": 1.3, "blocks": 1.3,
           "turnovers": 1.3, "shots": 1.05, "goals": 0.9, "saves": 0.9, "blocked_shots": 1.4,
           "rush_rec_yds": 8.6, "touchdowns": 1.2, "pass_tds": 1.55, "completions": 2.1}
_SPREAD_NHL = {"points": 1.0, "assists": 1.0}


def _spread_for(dist):
    stat = dist.get("stat")
    if str(dist.get("sport") or "").upper() == "NHL" and stat in _SPREAD_NHL:
        return _SPREAD_NHL[stat]
    return _SPREAD.get(stat)


def _esc(value):
    text = "" if value is None else str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def stats_for(sport):
    """The slider stats a league actually has. Empty means don't draw it."""
    sport = str(sport or "").upper()
    if sport == "NHL":
        return tuple(s for s in STATS if s["id"] in ("points", "assists")) + NHL_MORE
    if sport == "NFL":
        return NFL_STATS + NFL_MORE
    if sport in ("MLB", "NCAAF"):
        return ()
    return STATS + NBA_MORE


def is_extra(stat_id):
    """A stat that only gets a chip when the book posts it for the player."""
    # Saves are a goalie's only stat, so they always show.
    return stat_id != "saves" and any(s["id"] == stat_id for s in NBA_MORE + NHL_MORE + NFL_MORE)


def spec_by_id(stat_id):
    for spec in ALL_STATS:
        if spec["id"] == stat_id:
            return spec
    return None


def spec_by_label(label):
    text = str(label or "").strip().lower()
    for spec in ALL_STATS:
        if spec["label"].lower() == text or text in spec["markets"]:
            return spec
    return None


def stat_id_for_market(market):
    spec = spec_by_label(market)
    return spec["id"] if spec else None


def label_for(stat_id):
    spec = spec_by_id(stat_id)
    return spec["label"] if spec else ""


def _bin(value):
    fv = _num(value)
    if fv is None:
        return None
    rnd = round(fv)
    if abs(fv - rnd) < 1e-6:
        return int(rnd)
    return round(fv, 2)


def coerce_counts(counts):
    """Histogram keys back to numbers. Session state may stringify them."""
    out = {}
    if not isinstance(counts, dict):
        return out
    for key, n in counts.items():
        fv = _num(key)
        try:
            ni = int(n)
        except (TypeError, ValueError):
            continue
        if fv is None or ni <= 0:
            continue
        slot = int(fv) if abs(fv - round(fv)) < 1e-6 else round(fv, 2)
        out[slot] = out.get(slot, 0) + ni
    return out


def median_counts(counts):
    """Upper-middle of the histogram, matching the sim's sorted median index."""
    counts = coerce_counts(counts)
    total = sum(counts.values())
    if total <= 0:
        return None
    need = total // 2
    run = 0
    last = None
    for value in sorted(counts):
        last = value
        run += counts[value]
        if run > need:
            return float(value)
    return None if last is None else float(last)


def pack_counts(values):
    """Compress one stat's trials into an exact histogram plus mean and median.

    Returns None when nothing usable was passed. A numpy array iterates fine;
    this module does not import the simulator.
    """
    if values is None:
        return None
    try:
        iterator = iter(values)
    except TypeError:
        return None
    counts = {}
    total = 0.0
    n = 0
    for value in iterator:
        slot = _bin(value)
        fv = _num(value)
        if slot is None or fv is None:
            continue
        counts[slot] = counts.get(slot, 0) + 1
        total += fv
        n += 1
    if not n:
        return None
    return {
        "kind": "trials",
        "counts": counts,
        "mean": total / n,
        "median": median_counts(counts),
        "runs": n,
    }


def _pack_yards(values):
    """Trial pack for a decimal stat, in half-yard bins.

    A value sitting on a whole or half yard keeps its own bin; anything between
    goes to the middle of its half-yard. Every whole and half line then reads
    exactly what the raw trials would, without storing thousands of decimals.
    """
    import numpy as np
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if not arr.size:
        return None
    twice = arr * 2
    down = np.floor(twice)
    slots, n = np.unique(np.where(twice == down, down / 2, down / 2 + 0.25), return_counts=True)
    return {
        "kind": "trials",
        "counts": {float(v): int(c) for v, c in zip(slots, n)},
        "mean": float(arr.mean()),
        "median": float(np.median(arr)),
        "runs": int(arr.size),
    }


def _trials_for(stats, key):
    """Trials for a sim key. A combo such as pts+reb adds its parts game by game."""
    if "+" not in key:
        return stats.get(key)
    parts = [stats.get(k) for k in key.split("+")]
    if any(p is None for p in parts):
        return None
    return [sum(vals) for vals in zip(*parts)] if isinstance(parts[0], list) else sum(parts[1:], parts[0] + 0.0)


def bundle_from_stats(stats):
    """{stat id: trial pack} for whichever slider stats this player has."""
    if not isinstance(stats, dict):
        return {}
    out = {}
    for spec in ALL_STATS:
        arr = used = None
        for key in spec["keys"]:
            arr = _trials_for(stats, key)
            if arr is not None:
                used = key
                break
        if arr is None:
            continue
        # The same binning is exact for whole numbers, and far quicker on arrays.
        fast = spec["id"] in _YARDS or hasattr(arr, "dtype")
        packed = _pack_yards(arr) if fast else pack_counts(arr)
        if packed and packed["mean"] >= _MIN_MEAN.get(spec["id"], -1):
            # Which sim stat this came from, so the caller can apply the same
            # calibration the sim card uses for it.
            packed["key"] = used
            out[spec["id"]] = packed
    return out


def _over_counts(counts, line):
    line = _num(line)
    if line is None:
        return None
    over = under = 0
    for value, n in coerce_counts(counts).items():
        if value > line:
            over += n
        elif value < line:
            under += n
    if over + under == 0:
        return None
    return over / (over + under)


def _over_values(values, line):
    packed = pack_counts(values)
    if not packed:
        return None
    return _over_counts(packed["counts"], line)


def _normsinv(p):
    """Inverse standard-normal CDF (Acklam). p is clipped to (0, 1)."""
    p = min(max(float(p), 1e-12), 1.0 - 1e-12)
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / \
                ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _norm_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _side_over(side):
    return str(side or "Over") not in ("Under", "No", "Lower")


def _anchor_over(dist):
    """Posted sim chance as an over share, 0-1. Stored probs are 0-100."""
    p = _num(dist.get("prob"))
    if p is None:
        return None
    share = p / 100.0
    if not _side_over(dist.get("side")):
        share = 1.0 - share
    if not math.isfinite(share):
        return None
    return min(max(share, 0.0), 1.0)


def _summary_params(dist):
    median = _num(dist.get("median"))
    mean = _num(dist.get("mean"))
    mu = mean if mean is not None else median
    p10, p90 = _num(dist.get("p10")), _num(dist.get("p90"))
    anchor = _num(dist.get("anchor"))
    if anchor is None:
        anchor = _num(dist.get("line"))
    p_over = _anchor_over(dist)
    z = None
    if anchor is not None and p_over is not None:
        z = _normsinv(1.0 - min(max(p_over, 1e-4), 1.0 - 1e-4))
    center = mu if mu is not None else anchor
    if center is None:
        return None
    if p10 is not None and p90 is not None and p90 > p10:
        typical = (p90 - p10) / (2 * 1.2815515655446004)
    else:
        # Counting stats spread out roughly with the square root of the average.
        typical = max(1.0, 1.6 * math.sqrt(abs(center)))
    if z is None:
        return center, typical
    spread = _spread_for(dist)
    if spread:
        sigma = spread * math.sqrt(max(abs(center), 1.0))
        return anchor - z * sigma, sigma
    # Stat unknown. Two points (the median and the posted chance) can give the spread, but
    # the saved median is rounded: near the line that spread comes out far too
    # wide, too narrow, or undefined. Then use the typical spread instead.
    sigma = None
    if mu is not None and abs(z) > 1e-6:
        fitted = (anchor - mu) / z
        if 0.6 * typical <= fitted <= 1.8 * typical:
            sigma = fitted
    if sigma is None:
        sigma = typical
    # Always pass through the chance the card quotes at the posted line.
    return anchor - z * sigma, sigma


def _summary_over(dist, line):
    params = _summary_params(dist)
    line = _num(line)
    if not params or line is None:
        return None
    mu, sigma = params
    return min(max(_norm_sf((line - mu) / sigma), 0.0), 1.0)


def over_rate(dist, line):
    """P(stat clears line), pushes excluded. None when it cannot be said.

    Trial histograms and raw trial lists are exact. A summary kind ignores
    any leftover counts and uses the fitted curve. A bare sequence is trials.
    """
    if not isinstance(dist, dict):
        return _over_values(dist, line)
    kind = dist.get("kind")
    if kind != "summary":
        counts = coerce_counts(dist.get("counts"))
        if counts:
            return _over_counts(counts, line)
        trials = dist.get("trials")
        if trials is None:
            trials = dist.get("values")
        if trials is not None:
            return _over_values(trials, line)
    if kind == "none":
        return None
    if kind == "summary" or dist.get("median") is not None or dist.get("mean") is not None \
            or dist.get("prob") is not None:
        return _summary_over(dist, line)
    return None


def american(p):
    """Fair American odds for a probability. Even money is +100."""
    p = _num(p)
    if p is None or not 0 < p < 1:
        return None
    if abs(p - 0.5) < 1e-9:
        return 100
    if p > 0.5:
        return -int(round(100 * p / (1 - p)))
    return int(round(100 * (1 - p) / p))


def format_american(p):
    n = american(p)
    if n is None:
        return "—"
    return f"+{n}" if n > 0 else str(n)


def fmt_num(value):
    n = _num(value)
    if n is None:
        return "—"
    if abs(n - round(n)) < 0.05:
        return str(int(round(n)))
    return f"{n:.1f}"


def versus(line, book):
    """How the chosen threshold sits against the posted book line."""
    line, book = _num(line), _num(book)
    if line is None or book is None:
        return ""
    gap = book - line
    if abs(gap) < 0.05:
        return f"Same as the book line ({fmt_num(book)})"
    word = "below" if gap > 0 else "above"
    return f"{fmt_num(abs(gap))} {word} the book line of {fmt_num(book)}"


def _runs(dist):
    runs = _num(dist.get("runs"))
    if runs is not None and runs > 0:
        return int(runs)
    counts = coerce_counts(dist.get("counts"))
    total = sum(counts.values())
    return total or None


def describe(dist):
    """One sentence saying whether the percentage is trials, a summary, or absent."""
    dist = dist if isinstance(dist, dict) else {"kind": "none"}
    kind = dist.get("kind")
    if kind != "summary" and (coerce_counts(dist.get("counts")) or dist.get("trials") is not None
                              or dist.get("values") is not None):
        kind = "trials"
    if kind == "trials":
        n = _runs(dist)
        if n:
            return f"From {n:,} simulated games."
        return "From this game's simulated runs."
    if kind == "summary" or (kind != "none" and (
            dist.get("median") is not None or dist.get("prob") is not None or dist.get("mean") is not None)):
        extra = []
        if _num(dist.get("median")) is not None:
            extra.append(f"median {fmt_num(dist.get('median'))}")
        anchor = dist.get("anchor") if dist.get("anchor") is not None else dist.get("line")
        prob = _num(dist.get("prob"))
        if _num(anchor) is not None and prob is not None:
            under = "" if _side_over(dist.get("side")) else "Under "
            extra.append(f"{prob:.1f}% {under}at {fmt_num(anchor)}")
        tail = f" ({', '.join(extra)})" if extra else ""
        return f"Estimated from the saved sim summary{tail}. Not the raw trial list."
    return "This game hasn't been simulated yet."


def kind_of(dist):
    dist = dist if isinstance(dist, dict) else {}
    if dist.get("kind") == "summary":
        return "summary"
    if coerce_counts(dist.get("counts")) or dist.get("trials") is not None or dist.get("values") is not None:
        return "trials"
    if dist.get("kind") == "none":
        return "none"
    if dist.get("median") is not None or dist.get("mean") is not None or dist.get("prob") is not None:
        return "summary"
    return "none"


def _reach(dist, stat_id, center):
    """How far the slider runs each side of the middle, from how much the stat moves."""
    wide = _spread_for(dict(dist, stat=stat_id)) or 1.6
    return max(20.0 if stat_id in _YARDS else 3.0, 1.3 * wide * math.sqrt(max(center, 1.0)))


def slider_bounds(dist, book_line=None, stat_id="points"):
    """(lo, hi, step, default) covering the book line. Half steps, or whole yards."""
    yards = stat_id in _YARDS
    step = 0.5
    dist = dist if isinstance(dist, dict) else {}
    span = _SPAN.get(stat_id) or _SPAN["points"]
    counts = coerce_counts(dist.get("counts")) if dist.get("kind") != "summary" else {}
    median = _num(dist.get("median"))
    book = _num(book_line)
    if counts:
        total = sum(counts.values())

        def quantile(p):
            need = max(1, math.ceil(total * p))
            run = 0
            last = None
            for value in sorted(counts):
                last = value
                run += counts[value]
                if run >= need:
                    return value
            return last

        lo_v, hi_v = quantile(0.02), quantile(0.98)
    elif median is not None:
        p10, p90 = _num(dist.get("p10")), _num(dist.get("p90"))
        if p10 is not None and p90 is not None and p90 > p10:
            lo_v, hi_v = p10, p90
        else:
            reach = _reach(dist, stat_id, median)
            lo_v, hi_v = median - reach, median + reach
    elif book is not None:
        reach = _reach(dist, stat_id, book)
        lo_v, hi_v = book - reach, book + reach
    else:
        lo_v, hi_v = span[0], span[1]
    if book is not None:
        lo_v = min(lo_v, book)
        hi_v = max(hi_v, book)
    if yards:
        # Whole-yard steps that land on the book line, or on half yards without one.
        step = 1.0
        default = book if book is not None else math.floor(median if median is not None else span[2]) + 0.5
        default = max(0.0, round(default * 2) / 2)
        below = min(math.floor(default), max(0, math.ceil(default - max(lo_v, 0.0))), 120)
        above = min(max(1, math.ceil(hi_v - default)), 120)
        return float(default - below), float(default + above), step, float(default)
    if book is None and median is not None:
        median = math.floor(median) + 0.5  # start where a book would hang it
        hi_v = max(hi_v, median)
    # Over 0 only drops the zeros as pushes and reads 99.9%. Nobody posts it.
    floor = 0.5 if book is None else min(0.5, max(book, 0.0))
    lo = max(floor, math.floor(float(lo_v) * 2) / 2)
    hi = math.ceil(float(hi_v) * 2) / 2
    hi = max(hi, lo + step)
    if hi - lo > 80:
        center = book if book is not None else (median if median is not None else span[2])
        lo = max(0.0, math.floor((center - 30) * 2) / 2)
        hi = math.ceil((center + 30) * 2) / 2
    steps = max(1, int(round((hi - lo) / step)))
    hi = round(lo + steps * step, 10)
    default = book if book is not None else (median if median is not None else span[2])
    default = lo + round((min(max(default, lo), hi) - lo) / step) * step
    default = round(min(max(default, lo), hi), 10)
    return round(lo, 10), round(hi, 10), step, default



def wilson_interval(successes, trials, z=1.959963984540054):
    """95% Wilson interval for a Monte Carlo proportion (not model uncertainty).

    Uses the effective non-push trials. This describes simulation sampling
    noise only; it does not include projection, injury, or calibration error.
    """
    try:
        n = int(trials)
        k = int(successes)
        z = float(z)
    except (TypeError, ValueError, OverflowError):
        return None
    if n <= 0 or k < 0 or k > n or not math.isfinite(z) or z <= 0:
        return None
    # Preserve exact logical bounds when the sample has no wins or no losses.
    if k == 0:
        p = 0.0
    elif k == n:
        p = 1.0
    else:
        p = k / n
    z2 = z * z
    den = 1 + z2 / n
    center = (p + z2 / (2 * n)) / den
    half = z * math.sqrt((p * (1 - p) / n) + z2 / (4 * n * n)) / den
    lower = 0.0 if k == 0 else max(0.0, center - half)
    upper = 1.0 if k == n else min(1.0, center + half)
    return lower, upper


def _trial_interval(dist, line):
    """Uncalibrated Monte Carlo interval at a line; pushes are excluded."""
    counts = coerce_counts(dist.get("counts")) if isinstance(dist, dict) else {}
    threshold = _num(line)
    if threshold is None or not counts:
        return None
    over = sum(n for value, n in counts.items() if value > threshold)
    under = sum(n for value, n in counts.items() if value < threshold)
    return wilson_interval(over, over + under)

def quote(dist, line, book_line=None, stat="Points", calibrate=None):
    """Everything the slider card shows for one threshold.

    calibrate(over share, sim stat key) puts a trial count on the same scale as
    the sim card, which never shows the raw count. A saved summary's chance is
    already on that scale, so it is left alone.
    """
    dist = dist if isinstance(dist, dict) else {"kind": "none"}
    kind = kind_of(dist)
    priced = dict(dist, kind=kind)
    hit = None if kind == "none" else over_rate(priced, line)
    # Keep sampling uncertainty on the raw simulation share. Calibration can
    # move the displayed estimate, but must not be applied to this interval.
    sampling_interval = _trial_interval(priced, line) if kind == "trials" else None
    adjusted = False
    if hit is not None and kind == "trials" and calibrate is not None and dist.get("key"):
        fixed = _num(calibrate(hit, dist["key"]))
        if fixed is not None:
            hit, adjusted = min(max(fixed, 0.0), 1.0), True
    mean = _num(dist.get("mean"))
    median = _num(dist.get("median"))
    if mean is None and kind == "trials":
        counts = coerce_counts(dist.get("counts"))
        total = sum(counts.values())
        if total:
            mean = sum(float(v) * n for v, n in counts.items()) / total
    if median is None and kind == "trials":
        median = median_counts(dist.get("counts"))
    if mean is None and kind == "summary":
        # The board often stores a median and no mean. The median is the
        # sim's own number; the fitted curve's center is not.
        params = _summary_params(priced)
        mean = median if median is not None else (params[0] if params else None)
    return {
        "stat": stat or "Stat",
        "line": _num(line),
        "hit": hit,
        "sampling_interval": sampling_interval,
        "fair": None if hit is None else american(hit),
        "fair_text": "—" if hit is None else format_american(hit),
        "mean": mean,
        "median": median,
        "runs": _runs(dist) if kind == "trials" else _runs(dist),
        "kind": kind,
        "label": (
            "Every simulated game pushed this line."
            if kind == "trials" and hit is None
            else describe(priced if kind != "none" else {"kind": "none"})
            + (" Adjusted for past results, same as the sim chance." if adjusted else "")
        ),
        "versus": versus(line, book_line),
        "book_line": _num(book_line),
    }


def quote_html(q):
    """Midnight Pop card. Self-contained so the sim tab and research both match."""
    q = q if isinstance(q, dict) else {}
    stat = _esc(q.get("stat") or "Stat")
    # Keep the exact threshold in the result card when users scroll or compare cards.
    line = _num(q.get("line"))
    line_label = f" · {fmt_num(line)}" if line is not None else ""
    if q.get("hit") is None:
        body = f'<div class="note">{_esc(q.get("label") or "This game hasn\'t been simulated yet.")}</div>'
    else:
        tiles = q.get("tiles") or (
            (f"Over {fmt_num(q.get('line'))}", f"{q['hit'] * 100:.1f}%"),
            ("Fair odds", q.get("fair_text") or "—"),
            ("Sim average", fmt_num(q.get("mean"))),
            ("Median", fmt_num(q.get("median"))),
        )
        cells = "".join(
            f'<div><small>{_esc(lab)}</small><b>{_esc(val)}</b></div>'
            for lab, val in tiles
        )
        note_parts = [q.get("versus") or "", q.get("label") or ""]
        interval = q.get("sampling_interval")
        if isinstance(interval, (tuple, list)) and len(interval) == 2:
            note_parts.append(
                "Raw sim 95% sampling interval "
                f"{interval[0] * 100:.1f}–{interval[1] * 100:.1f}% (sampling noise only; not model uncertainty)"
            )
        note = " · ".join(part for part in note_parts if part)
        body = f'<div class="tiles">{cells}</div><div class="note">{_esc(note)}</div>'
    return (
        '<style>'
        '.pm-simline{background:linear-gradient(180deg,#142038 0%,#0C1425 100%);'
        'border:1px solid rgba(148,178,224,.22);border-radius:18px;padding:12px;margin:8px 0;'
        'color:#F4F8FF;box-shadow:0 10px 26px rgba(0,0,0,.42),inset 0 1px 0 rgba(255,255,255,.05)}'
        '.pm-simline h3{margin:0 0 8px;font-size:13px;letter-spacing:.06em;text-transform:uppercase;'
        'color:#9BAAC2;font-weight:700}'
        '.pm-simline .tiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}'
        '.pm-simline .tiles div{background:rgba(7,11,20,.45);border-radius:10px;padding:8px 8px 6px;min-width:0}'
        '.pm-simline small{display:block;color:#9BAAC2;font-size:11px}'
        '.pm-simline b{display:block;font-size:18px;color:#F4F8FF;font-variant-numeric:tabular-nums}'
        '.pm-simline .note{color:#9BAAC2;font-size:12px;margin-top:8px;line-height:1.4}'
        '@media(min-width:800px){.pm-simline .tiles{grid-template-columns:repeat(4,minmax(0,1fr))}}'
        '</style>'
        f'<section class="pm-simline"><h3>{_esc(q.get("title") or "Sim line")} · {stat}{line_label}</h3>{body}</section>'
    )


# ----- moneyline and spread ----------------------------------------------
# One slider for both: a moneyline is winning by any margin, a spread moves
# that bar. The line is written the way books write it (-3.5 = win by 4+).

# Spread of the final margin in the full-roster sims (Dec 22 2026). Only used
# past the lines the board prices; checked against held-out sims there.
MARGIN_SD = {"NBA": 13.0, "NHL": 2.5, "NFL": 14.0}
_MARGIN_REACH = {"NBA": 15, "NHL": 3, "NFL": 14}


def _logit(p):
    p = min(max(float(p), 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def margin_options(sport, posted=None):
    """Lines from easiest to hardest: +15.5 ... 0 (the moneyline) ... -15.5."""
    reach = _MARGIN_REACH.get(str(sport or "").upper())
    if not reach:
        return []
    posted = _num(posted)
    if posted is not None:
        reach = max(reach, int(abs(posted)) + 3)
    # A half-point spread is nearly the moneyline (they differ only on a tie),
    # so it is offered only when a book actually posts it.
    plus = [n + 0.5 for n in range(1, reach + 1)]
    out = set(plus) | {-n for n in plus} | {0.0}
    if posted is not None:
        out.add(posted)
    return sorted(out, reverse=True)


def margin_label(line):
    line = _num(line) or 0.0
    return "Moneyline" if line == 0 else f"{line:+g}"


def margin_words(team, line):
    line = _num(line) or 0.0
    if line == 0:
        return f"{team} win"
    if abs(line - round(line)) < 1e-9:
        n = int(abs(line))
        return (f"{team} win by more than {n}" if line < 0
                else f"{team} win, or lose by less than {n}") + f" (exactly {n} is a push)"
    if line < 0:
        return f"{team} win by {math.ceil(-line)} or more"
    if line < 1:
        return f"{team} win or tie"
    return f"{team} win, or lose by {math.floor(line)} or less"


def win_chances(home, away):
    """(home, away) chance to win with ties left out, since a tie pushes a moneyline."""
    home, away = _num(home), _num(away)
    if home is None or away is None or home < 0 or away < 0 or home + away <= 0:
        return 0.5, 0.5
    return home / (home + away), away / (home + away)


def margin_from_trials(margins, win=None):
    """Sim margins for one team. win is the chance shown on screen for it."""
    import numpy as np
    arr = np.asarray(margins)
    if not arr.size:
        return {"kind": "none"}
    slots, n = np.unique(arr, return_counts=True)
    out = {"kind": "trials", "counts": {int(v): int(c) for v, c in zip(slots, n)},
           "runs": int(arr.size), "mean": float(arr.mean()), "median": float(np.median(arr))}
    win = _num(win)
    raw = _over_counts(out["counts"], 0)
    if win is not None and raw is not None and 0 < win < 1:
        out["shift"] = _logit(win) - _logit(raw)
    return out


def margin_from_board(rows, team, sport):
    """The board's own chances for one team: moneyline plus every posted spread."""
    found = {}
    for r in rows or []:
        if not isinstance(r, dict) or r.get("side") != team:
            continue
        line = 0.0 if r.get("market") == "Moneyline" else _num(r.get("point"))
        p = _num(r.get("prob"))
        if r.get("market") not in ("Moneyline", "Spread") or line is None or p is None or not 0 < p < 100:
            continue
        # The main line wins over an alternate at the same number.
        if line not in found or not r.get("alt"):
            found[line] = p / 100.0
    points, best = [], 0.0
    for line in sorted(found):
        best = max(best, found[line])  # more points can never hurt
        points.append((line, best))
    if not points or str(sport or "").upper() not in MARGIN_SD:
        return {"kind": "none"}
    return {"kind": "board", "points": points, "sport": str(sport).upper()}


def margin_rate(dist, line):
    """Chance the team covers this line, pushes left out."""
    dist = dist if isinstance(dist, dict) else {}
    line = _num(line)
    if line is None:
        return None
    if dist.get("kind") == "trials":
        p = _over_counts(dist.get("counts"), -line)
        if p is None:
            return None
        if not dist.get("shift"):
            return p
        return 1 / (1 + math.exp(-(_logit(p) + dist["shift"])))
    pts = dist.get("points")
    if dist.get("kind") != "board" or not pts:
        return None
    at = [(x, _normsinv(p)) for x, p in pts]
    sd = MARGIN_SD[dist["sport"]]
    if line <= at[0][0]:
        z = at[0][1] + (line - at[0][0]) / sd
    elif line >= at[-1][0]:
        z = at[-1][1] + (line - at[-1][0]) / sd
    else:
        for (a, za), (b, zb) in zip(at, at[1:]):
            if a <= line <= b:
                z = za + (zb - za) * (line - a) / (b - a)
                break
    return _norm_sf(-z)


def margin_quote(dist, team, line, price=None):
    """Card for quote_html: the chance, fair odds, and the book's price if it posts this line."""
    hit = margin_rate(dist, line)
    title = "Moneyline" if not _num(line) else "Spread"
    if hit is None:
        return {"hit": None, "stat": team, "title": title,
                "label": "No moneyline or spread is priced for this game yet."}
    price = _num(price)
    if dist.get("kind") == "trials":
        label = f"From {dist['runs']:,} simulated games, matched to the win chance shown above."
    elif any(abs(x - line) < 1e-9 for x, _ in dist["points"]):
        label = "The app's chance for this posted line."
    else:
        label = "Estimated from the app's chances at the posted moneyline and spread."
    return {
        "hit": hit, "stat": team, "title": title, "line": _num(line), "label": label,
        "versus": margin_words(team, line),
        "tiles": (("Line", "To win" if not _num(line) else margin_label(line)), ("Chance", f"{hit * 100:.1f}%"), ("Fair odds", format_american(hit)),
                  ("Best price", "—" if price is None else f"{price:+.0f}")),
    }
