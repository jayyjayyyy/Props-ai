"""Fitted dispersion for player props — pure helpers, no I/O, no DB.

The stats model used one static negative-binomial shape per market/sport
(model.NB_SHAPE*): every rebounder got the same game-to-game spread. Here the
spread is fitted from the player's own game values, which the model already
has in hand, and shrunk toward that market prior:

    phi_hat = max(0, (var - mu) / mu^2)          method of moments, NB var = mu + phi*mu^2
    phi     = w * phi_hat + (1 - w) * phi0,  w = n_eff / (n_eff + K),  K = 25

so a 5-game log barely moves off the prior, a 60-game log mostly speaks for
itself, and a steady player prices tighter than a volatile one in the same
market. phi is clamped to [0, PHI_MAX] so a tiny-mean count (NHL goals,
prior phi = 1.33) cannot explode.

What this deliberately does NOT include, because model.outcome_spread adds
it separately and double-counting would widen every tail:
  * mean uncertainty  (his average is estimated from n games).
Minutes/usage CV is the opposite case: per-game totals already swing with
the minutes he played, so phi here already contains that swing.
outcome_spread carves the minutes share out and puts it back
(intrinsic = max(phi - cv^2, floor); total = intrinsic + cv^2) rather than
adding cv^2 on top, and sim.py spends the minutes multiplier out of the
same phi budget as correlation. phi here is the player's total
game-to-game overdispersion, minutes included.

League dispersion from stored logs: league_phi_from_logs() is a pure pooled
aggregate over rows a caller already fetched (e.g. the props_player_game_logs
pull the DvP code makes). Nothing here queries per prop. A caller that has
such an aggregate may park it in the small cache below; model.outcome_spread
then uses it as the prior phi0 in place of the static table, and falls back
to the static table when the cache is empty (the default).
"""
import math

K_SHRINK = 25.0
PHI_MAX = 2.5
PHI_HAT_MAX = 3.0

_LEAGUE_PHI = {}   # (sport, market) -> {"phi": float, "n": int}; caller-populated, see above


def _clean(vals, weights):
    raw = list([] if vals is None else vals)
    wraw = list(weights) if weights else []
    vals, w = [], []
    for i, v in enumerate(raw):
        try:
            fv = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(fv):
            continue
        try:
            fw = float(wraw[i]) if i < len(wraw) else (0.9 ** i if wraw else 1.0)
        except (TypeError, ValueError):
            fw = 0.9 ** i
        if not math.isfinite(fw) or fw < 0:
            continue
        vals.append(fv); w.append(fw)
    return vals, w


def moments(vals, weights=None):
    """Weighted (mu, var, n, n_eff) of game values. var is the population form."""
    vals, w = _clean(vals, weights)
    tot = sum(w)
    if not vals or tot <= 0:
        return 0.0, 0.0, 0, 0.0
    mu = sum(a * v for a, v in zip(w, vals)) / tot
    var = sum(a * (v - mu) ** 2 for a, v in zip(w, vals)) / tot
    n_eff = tot * tot / sum(a * a for a in w)
    return mu, var, len(vals), n_eff


def _unbiased_var(var, n_eff):
    """Population-form weighted variance -> unbiased estimate.

    E[var_pop] = (1 - sum(w^2)/(sum w)^2) * sigma^2 = (1 - 1/n_eff) sigma^2
    for iid games, so the raw moment understated phi by ~15-20% at the
    10-20 game logs players actually have (recency weights cap n_eff near
    19 however long the log is) -- tails priced too thin exactly where the
    fit is meant to speak. Synthetic NB recovery: mean phi_hat at n=20,
    phi=0.5 was 0.44 before, 0.48 after (rest is ratio/clamp bias, which
    shrinkage toward the prior then handles)."""
    return var / (1.0 - 1.0 / n_eff) if n_eff > 1.0 else var


def phi_moment(vals, weights=None):
    """Method-of-moments NB overdispersion of one player's game values."""
    mu, var, n, n_eff = moments(vals, weights)
    if mu <= 0 or n < 2:
        return 0.0
    return min(max(0.0, (_unbiased_var(var, n_eff) - mu) / (mu * mu)), PHI_HAT_MAX)


def shrink_phi(phi_hat, phi0, n, k=K_SHRINK):
    """Shrink a fitted phi toward the market prior; n is (effective) games."""
    n = max(float(n or 0.0), 0.0)
    w = n / (n + k) if n > 0 else 0.0
    phi = w * float(phi_hat or 0.0) + (1 - w) * float(phi0 or 0.0)
    return min(max(phi, 0.0), PHI_MAX)


def fitted_phi(vals, phi0=0.0, weights=None, k=K_SHRINK):
    """Player-specific phi shrunk to the market prior, with provenance.

    Returns dict(phi, phi_hat, phi_prior, n, n_eff, mu, var, weight, source).
    source is "prior" (no usable log), "player" (no market prior to shrink
    to), or "player+prior"."""
    mu, var, n, n_eff = moments(vals, weights)
    phi_hat = phi_moment(vals, weights)
    phi0 = float(phi0 or 0.0); phi0 = min(max(phi0,0.0),PHI_MAX) if math.isfinite(phi0) else 0.0
    phi = shrink_phi(phi_hat, phi0, n_eff, k)
    w = n_eff / (n_eff + k) if n_eff > 0 else 0.0
    source = "prior" if n < 2 else ("player" if phi0 <= 0 else "player+prior")
    return {"phi": phi, "phi_hat": phi_hat, "phi_prior": phi0, "n": n,
            "n_eff": round(n_eff, 2), "mu": mu, "var": var,
            "weight": round(w, 3), "source": source}


def continuous_moments(vals, weights=None):
    """(mu, sd, cv, skew) for a smooth stat; skew is the weighted third moment."""
    vals, w = _clean(vals, weights)
    mu, var, n, _ = moments(vals, weights)
    sd = math.sqrt(var)
    if not vals or sd <= 0:
        return mu, sd, 0.0, 0.0
    tot = sum(w)
    skew = sum(a * ((v - mu) / sd) ** 3 for a, v in zip(w, vals)) / tot
    return mu, sd, (sd / mu if mu > 0 else 0.0), skew


def shrink_cv(cv, cv0, n, k=K_SHRINK):
    """Same shrinkage shape as shrink_phi, for a continuous stat's CV."""
    n = max(float(n or 0.0), 0.0)
    w = n / (n + k) if n > 0 else 0.0
    return min(max(w * float(cv or 0.0) + (1 - w) * float(cv0 or 0.0), 0.0), 2.0)


def fitted_usage_cv(vals, weights=None, prior=0.18, k=8.0, cap=0.35):
    """Minutes/usage CV fitted from his recent usage log, shrunk to a prior.

    The old estimate was the raw population CV of the last 15 games: at
    5-15 games that understates variance (population form) yet swings
    wildly game to game, and one short-stint outlier could pin it at the
    cap. Here: recency-weighted, unbiased variance, then shrunk toward a
    typical rotation CV (prior, not fitted) with k games of weight, so a
    steady starter prices steady and a volatile bench role prices volatile
    only as the log earns it. Zero/DNP entries are excluded by the caller
    (a DNP voids the prop; it is not a zero-minute draw). Returns 0.0
    without at least 5 usable games."""
    vals, w = _clean(vals, weights)
    pairs = [(v, a) for v, a in zip(vals, w) if v > 0]
    if len(pairs) < 5:
        return 0.0
    mu, var, n, n_eff = moments([v for v, _ in pairs], [a for _, a in pairs])
    if mu <= 0:
        return 0.0
    cv_hat = math.sqrt(_unbiased_var(var, n_eff)) / mu
    wgt = n_eff / (n_eff + k) if n_eff > 0 else 0.0
    cv = wgt * cv_hat + (1 - wgt) * float(prior or 0.0)
    return min(max(cv, 0.0), cap)


def nb_sf(k, mu, phi):
    """P(X >= k) for NB(mean mu, var mu + phi*mu^2); phi=0 is Poisson.

    Independent of model.nb_cdf (same recurrence, other tail) so tests can
    cross-check the two and alt ladders can be priced off one curve."""
    if k <= 0:
        return 1.0
    if mu <= 0:
        return 0.0
    if phi <= 1e-9:
        term, total = math.exp(-mu), 0.0
        for i in range(k):
            if i:
                term *= mu / i
            total += term
        return min(max(1.0 - total, 0.0), 1.0)
    r, q = 1.0 / phi, mu / (1.0 / phi + mu)
    term, total = (1 - q) ** r, 0.0
    for i in range(k):
        if i:
            term *= (i - 1 + r) / i * q
        total += term
    return min(max(1.0 - total, 0.0), 1.0)


def alt_tail_probs(lines, mu, phi):
    """P(over) at each alt line off one NB curve: monotone by construction."""
    return [nb_sf(int(math.floor(float(line))) + 1, mu, phi) for line in lines]


def enforce_monotone(probs, decreasing=True):
    """Isotonic fix for an alt ladder priced line-by-line (MC noise can make a
    higher Over line look likelier than a lower one). Cumulative min/max in
    ladder order; the first (lowest) line is never moved."""
    out, run = [], None
    for p in probs:
        p = min(max(float(p), 0.0), 1.0)
        run = p if run is None else (min(run, p) if decreasing else max(run, p))
        out.append(run)
    return out


def league_phi_from_logs(rows, player_key="player", value_key="value", min_games=5):
    """Pooled league phi from stored player-game rows a caller already has.

    Excess variance is pooled across players, sum(var_i - mu_i) / sum(mu_i^2)
    weighted by games, so high-mean players (where phi is identified) count
    most and one player's role change cannot set the league prior. Pure:
    pass rows from an existing props_player_game_logs pull; never query here.
    Returns {"phi", "players", "games"} or None without enough data."""
    by = {}
    for r in rows or []:
        try:
            v = float(r[value_key])
        except (KeyError, TypeError, ValueError):
            continue
        pk=r.get(player_key)
        if pk in (None,""): continue
        if not math.isfinite(v): continue
        by.setdefault(pk, []).append(v)
    num = den = 0.0
    players = games = 0
    for vals in by.values():
        if len(vals) < min_games:
            continue
        mu, var, n, n_eff = moments(vals)
        if mu <= 0:
            continue
        num += n * (_unbiased_var(var, n_eff) - mu)
        den += n * mu * mu
        players += 1
        games += n
    if players < 20 or den <= 0:
        return None
    return {"phi": min(max(num / den, 0.0), PHI_MAX), "players": players, "games": games}


def set_league_phi(sport, market, phi, n=0):
    """Park a league aggregate (see league_phi_from_logs) as the prior phi0."""
    try: phi=float(phi)
    except (TypeError,ValueError): return
    if math.isfinite(phi):
        _LEAGUE_PHI[(sport, market)] = {"phi": min(max(phi, 0.0), PHI_MAX),
                                         "n": int(n or 0)}


def league_phi(sport, market):
    """Cached league prior for (sport, market), or None -> static table."""
    hit = _LEAGUE_PHI.get((sport, market))
    return hit["phi"] if hit else None


def clear_league_phi():
    _LEAGUE_PHI.clear()
