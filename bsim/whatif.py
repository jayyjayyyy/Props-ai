"""Fast, non-mutating what-if re-sims: minutes, availability, market blend.

Overrides are applied to a clone of the cached game context. The original
D / g / out maps stay as they were. Minutes overrides set the player's
expected minutes (NBA) or TOI (NHL) and then the sim's own fill / dress
rules run. Availability IN/OUT uses the same `out` map and questionable
flags the live injury path already uses, including NBA fill_minutes and
the posted-lineup starter lift.
"""
from . import engine, trials
from .common import FIRST_RUNS, norm
from .sgp import run_trials
from .trials import blend_prob, clone_D, clone_game, fingerprint

DEFAULT_BLEND = engine.MKT  # 0.80, the validated prior


def _id_keys(D):
    ids = set()
    for _, p in _players(D):
        if p.get("id") is not None:
            ids.add(str(p["id"]))
    return ids


def _match_player(p, key, id_keys=None):
    """Exact id first. Names go through norm(), which strips digits, so an
    id like p0 must never be compared as a name (every P* would match)."""
    if key is None:
        return False
    if str(p.get("id")) == str(key):
        return True
    if id_keys is not None and str(key) in id_keys:
        return False
    return bool(norm(key)) and norm(p.get("n") or "") == norm(key)


def _players(D):
    for t, roster in (D.get("players") or {}).items():
        for p in roster:
            yield t, p


def apply_overrides(sport, D, g=None, out=None, minutes_overrides=None,
                    availability_overrides=None, starters=None, benched=None):
    """Return (D2, g2, out2, starters2, benched2) without mutating inputs."""
    sport = str(sport).upper()
    D2 = clone_D(D) if D is not None else None
    g2 = clone_game(g)
    out2 = dict(out or {})
    starters2 = set(starters or ())
    benched2 = set(benched or ())

    id_keys = _id_keys(D2) if D2 is not None else set()
    if availability_overrides and D2 is not None:
        for key, flag in availability_overrides.items():
            status = _avail_flag(flag)
            for t, p in _players(D2):
                if not _match_player(p, key, id_keys):
                    continue
                pid = p.get("id")
                if status == "OUT":
                    out2[pid] = True
                    p["out"] = True
                    p["q"] = False
                elif status == "IN":
                    out2[pid] = False
                    p["out"] = False
                    p["q"] = False
                    p["pp"] = 1.0
                    p["pr"] = 1.0
                    # A confirmed-in questionable player is treated as active;
                    # starter lift still applies if the caller listed him as a starter.
                    if pid in benched2:
                        benched2.discard(pid)
                elif status == "Q":
                    out2[pid] = False
                    p["out"] = False
                    p["q"] = True
                    p["force_q"] = True
                    p.setdefault("pp", 0.70)
        # MLB: drop OUT batters only when a replacement id is supplied as
        # {"id": "OUT", "replace": "other_id"} — a nine-man lineup cannot
        # silently shrink. Plain OUT on MLB is recorded on the clone and
        # left for the caller; the PA sim still needs nine ids.

    if minutes_overrides and D2 is not None:
        field = "toi" if sport == "NHL" else "min"
        if sport in ("NBA", "NHL"):
            for key, minutes in minutes_overrides.items():
                try:
                    target = float(minutes)
                except (TypeError, ValueError):
                    continue
                for t, p in _players(D2):
                    if _match_player(p, key, id_keys):
                        p[field] = target
                        if sport == "NBA" and target >= 20:
                            p["pr"] = 1.0
    return D2, g2, out2, starters2 or None, benched2 or None


def _avail_flag(flag):
    if flag is True or flag == 1:
        return "IN"
    if flag is False or flag == 0:
        return "OUT"
    s = str(flag).strip().upper()
    if s in ("IN", "ACTIVE", "PLAY", "YES"):
        return "IN"
    if s in ("OUT", "O", "SIT", "NO", "INACTIVE"):
        return "OUT"
    if s in ("Q", "GTD", "QUESTIONABLE", "DTD"):
        return "Q"
    return s


def resim(sport, D, g, L=None, n_trials=None, seed=None, minutes_overrides=None,
          availability_overrides=None, market_blend_weight=None, out=None,
          goalie=None, weather=None, starters=None, benched=None, start_lift=None,
          keep_full=True):
    """Re-simulate with overrides. Does not mutate D, g, or out.

    n_trials defaults to FIRST_RUNS (10k) so an interactive slider stays
    responsive; pass GAME_RUNS / DEEP_RUNS for a quoted price. seed makes
    the re-sim deterministic.
    """
    sport = str(sport).upper()
    before = fingerprint(D, g) if D is not None else None
    D2, g2, out2, st2, bn2 = apply_overrides(
        sport, D, g, out=out, minutes_overrides=minutes_overrides,
        availability_overrides=availability_overrides,
        starters=starters, benched=benched)
    n = FIRST_RUNS if n_trials is None else int(n_trials)
    mkt = DEFAULT_BLEND if market_blend_weight is None else float(market_blend_weight)
    mkt = min(1.0, max(0.0, mkt))
    R = run_trials(sport, D2, g2, L=L, n=n, seed=seed, mkt=mkt, out=out2,
                   goalie=goalie, weather=weather, starters=st2, benched=bn2,
                   start_lift=start_lift, keep_full=keep_full)
    R["whatif"] = {
        "minutes_overrides": dict(minutes_overrides or {}),
        "availability_overrides": dict(availability_overrides or {}),
        "market_blend_weight": mkt,
        "n_trials": n,
        "seed": seed,
        "mutated_input": False if before is None else fingerprint(D, g) != before,
    }
    if before is not None and fingerprint(D, g) != before:
        raise RuntimeError("what-if mutated the shared game context")
    return R


def blend_price(model_p, market_p, market_blend_weight=None):
    w = DEFAULT_BLEND if market_blend_weight is None else market_blend_weight
    return blend_prob(model_p, market_p, w)
