"""Walk-forward accuracy gate for history-trained challengers.

The warehouse (history_warehouse.py) is reference data only. This
harness is how a history-trained model earns its way into live
probabilities: expanding-window, time-ordered folds where each fold
trains/calibrates ONLY on games before the test block, then scores the
next block. Never random splits, never same-game leakage.

Input rows (dicts, from graded boards / closing lines / prop archives
once they exist):

  league, market            grouping keys
  commence_time             ISO start (or game_date)
  event_id                  game key; folds snap to event boundaries so
                            one game never straddles train/test
  outcome                   1/0 (or result win/loss/hit/miss)
  current_prob              shipped model probability (0-1)
  market_prob               sharp no-vig market probability (0-1)
  challenger_prob           history-trained model probability (0-1)
  feature_cutoff            optional ISO time the features were known;
                            rows with cutoff >= commence are dropped as
                            leakage and counted, never scored

Compared on identical test rows: current vs market alone vs challenger
vs blend. The blend weight (challenger vs market, logit space) is
chosen on the TRAIN block only, per fold, then applied to the test
block. Metrics: log loss, Brier, calibration error (ECE), n.

Honesty rules baked in:
  * A test sample under MIN_MEANINGFUL rows is reported as
    not-meaningful, not as a win or loss.
  * No accuracy claim is made here; the report only states the
    out-of-sample numbers and whether the pre-set gate passed.
  * Promotion gate (default): challenger-or-blend log loss beats BOTH
    current and market on the pooled test rows, with ECE no worse than
    current + 0.01, over at least MIN_MEANINGFUL test rows.
"""
import csv
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone


def _parse_time(value):
    """Parse a timestamp as an absolute UTC instant; naive values are UTC."""
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _time_sort_key(value):
    """Sort parseable timestamps by instant; preserve legacy ordering otherwise."""
    dt = _parse_time(value)
    return (0, dt.timestamp()) if dt is not None else (1, str(value or ""))


def _same_instant_key(value):
    dt = _parse_time(value)
    return dt.isoformat() if dt is not None else str(value or "")

MIN_MEANINGFUL = 200
# Dec 17 2026: whole-board shadow rows put dozens of correlated lines from
# one game into the test set, so 200 rows can be a single night. The gate
# also needs this many different games, which is what Justin was promised.
MIN_GAMES = 200
WEAK_SAMPLE = 1000
_MODELS = ("current", "market", "challenger", "blend")


def _prob(v):
    try:
        p = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(p):
        return None
    if p > 1:
        p = p / 100.0
    return p if 0 < p < 1 else None


def _outcome(row):
    y = row.get("outcome")
    if y in (0, 1, 0.0, 1.0, "0", "1"):
        return float(y)
    r = str(row.get("result") or "").lower()
    if r in ("win", "hit", "over"):
        return 1.0
    if r in ("loss", "miss", "under"):
        return 0.0
    return None


def _when(row):
    return str(row.get("commence_time") or row.get("game_date") or "")


def _event_key(row, index=None):
    """Stable game grouping, with conservative fallbacks when event_id is absent."""
    sport = str(row.get("sport") or row.get("league") or "").strip().casefold()
    event_id = row.get("event_id")
    if event_id not in (None, ""):
        return sport, "id", str(event_id).strip()
    start = _when(row)
    matchup = row.get("game") or row.get("matchup") or row.get("event_name")
    if not matchup:
        away, home = row.get("away_team"), row.get("home_team")
        if away and home:
            matchup = f"{away} @ {home}"
    if start and matchup:
        normalized = " ".join(str(matchup).casefold().split())
        # The same fixture can be supplied as either "Away @ Home" or
        # "Home @ Away" by different archives. Canonicalize the pair so
        # duplicate rows cannot straddle walk-forward train/test boundaries.
        teams = re.split(r"\s+(?:@|vs?\.?)\s+", normalized)
        if len(teams) == 2 and all(teams):
            normalized = " vs ".join(sorted(
                " ".join(team.split()) for team in teams))
        return sport, "time_matchup", _same_instant_key(start), normalized
    # A shared kickoff time is not an event identity. If neither an event
    # id nor a matchup is available, keep this row independent so unrelated
    # games cannot collapse into one fold or dominate one game's weight.
    return sport, "row", str(index if index is not None else id(row))


def prepare(rows):
    """(usable rows sorted by time, leakage_dropped, unusable_dropped).
    A row is usable only with an outcome and at least one model prob;
    per-model scoring later uses identical rows across models."""
    usable, leakage, dropped = [], 0, 0
    for r in rows or []:
        y = _outcome(r)
        probs = {m: _prob(r.get(f"{m}_prob")) for m in _MODELS[:3]}
        if y is None or not _when(r) or all(p is None for p in probs.values()):
            dropped += 1
            continue
        cutoff = r.get("feature_cutoff")
        if cutoff:
            cutoff_dt, commence_dt = _parse_time(cutoff), _parse_time(_when(r))
            # When both parse, compare absolute instants, not timezone spellings.
            # Keep the legacy string guard only for older non-ISO date labels.
            leaks = (cutoff_dt >= commence_dt if cutoff_dt and commence_dt
                     else str(cutoff) >= _when(r))
            if leaks:
                leakage += 1
                continue
        usable.append({**r, "_y": y, "_probs": probs, "_when": _when(r)})
    usable.sort(key=lambda r: (_time_sort_key(r["_when"]), _event_key(r)))
    return usable, leakage, dropped


def metrics(pairs):
    pairs = [(min(0.995, max(0.005, float(p))), float(y)) for p, y in pairs]
    n = len(pairs)
    if not n:
        return {"n": 0, "log_loss": None, "brier": None, "ece": None}
    ll = -sum(y * math.log(p) + (1 - y) * math.log(1 - p) for p, y in pairs) / n
    br = sum((p - y) ** 2 for p, y in pairs) / n
    ece = 0.0
    for lo in [i / 10 for i in range(10)]:
        xs = [(p, y) for p, y in pairs if lo <= p < lo + 0.1]
        if xs:
            ece += len(xs) / n * abs(
                sum(p for p, _ in xs) / len(xs)
                - sum(y for _, y in xs) / len(xs))
    return {"n": n, "log_loss": round(ll, 4), "brier": round(br, 4),
            "ece": round(ece, 4)}


def _logit(p):
    p = min(0.995, max(0.005, p))
    return math.log(p / (1 - p))


def _sigmoid(x):
    return 1 / (1 + math.exp(-x))


def blend_prob(challenger, market, weight):
    """Logit-space blend; weight is the challenger's share."""
    return _sigmoid(weight * _logit(challenger)
                    + (1 - weight) * _logit(market))


def fit_blend_weight(train_rows):
    """Grid-search challenger weight on TRAIN rows, giving each game equal weight.

    A game with 40 player props must not count as 40 independent examples
    against a game with one prop. Require 30 distinct game groups before
    learning a weight; repeated rows from one event cannot satisfy that
    minimum or dominate the objective.
    """
    groups = defaultdict(list)
    for i, r in enumerate(train_rows or []):
        probs = r.get("_probs") if isinstance(r, dict) else None
        if not isinstance(probs, dict):
            continue
        c, m, y = probs.get("challenger"), probs.get("market"), r.get("_y")
        if c is None or m is None or y not in (0, 1, 0.0, 1.0):
            continue
        groups[_event_key(r, i)].append((c, m, float(y)))
    if len(groups) < 30:
        # Without 30 independent games there is not enough evidence to
        # estimate a challenger weight. Stay on the market baseline rather
        # than assigning an arbitrary 50% share to an unvalidated model.
        return 0.0
    best_w, best_ll = 0.5, None
    for i in range(21):
        w = i / 20
        # Average within each game first, then across games. This avoids
        # treating a dense board as dozens of independent game outcomes.
        game_losses = []
        for pairs in groups.values():
            losses = []
            for c, m, y in pairs:
                p = min(0.995, max(0.005, blend_prob(c, m, w)))
                losses.append(-(y * math.log(p) + (1 - y) * math.log(1 - p)))
            game_losses.append(sum(losses) / len(losses))
        ll = sum(game_losses) / len(game_losses)
        if best_ll is None or ll < best_ll:
            best_w, best_ll = w, ll
    return best_w


def fold_edges(rows, folds):
    """Expanding-window edges snapped to event boundaries: no event_id
    appears on both sides of an edge (same-game leakage guard)."""
    n = len(rows)
    if n < 40 or folds < 1:
        return []
    first = max(20, n // (folds + 1))

    def snap(i):
        while 0 < i < n and _event_key(rows[i], i) == _event_key(rows[i - 1], i - 1):
            i += 1
        return i

    edges = [snap(first)]
    for k in range(1, folds + 1):
        e = snap(n if k == folds else first + (n - first) * k // folds)
        if e > edges[-1]:
            edges.append(e)
    return edges if len(edges) > 1 else []



def _promotion_gate(paired, test_n, game_n):
    """A single challenger or blend must beat both baselines on paired rows."""
    gate = {"passed": False, "reasons": [], "qualifying_models": []}
    if test_n < MIN_MEANINGFUL:
        gate["reasons"].append(
            f"only {test_n} complete out-of-sample rows shared by current, market, and challenger; need {MIN_MEANINGFUL}+ before this means anything")
        return gate
    if game_n < MIN_GAMES:
        gate["reasons"].append(
            f"only {game_n} complete out-of-sample games shared by all models; need {MIN_GAMES}+ different games")
        return gate

    current = paired["current"]
    for candidate in ("challenger", "blend"):
        candidate_metrics = paired[candidate]
        reasons = []
        for rival in ("current", "market"):
            rival_ll = paired[rival]["log_loss"]
            candidate_ll = candidate_metrics["log_loss"]
            if rival_ll is None or candidate_ll is None:
                reasons.append(f"missing {rival} or {candidate} log loss")
            elif candidate_ll >= rival_ll:
                reasons.append(
                    f"log loss {candidate_ll} does not beat {rival} {rival_ll}")
        current_ece = current["ece"]
        candidate_ece = candidate_metrics["ece"]
        if (current_ece is not None and candidate_ece is not None
                and candidate_ece > current_ece + 0.01):
            reasons.append(
                f"calibration error {candidate_ece} worse than current "
                f"{current_ece} + 0.01")
        if not reasons:
            gate["qualifying_models"].append(candidate)
        else:
            gate["reasons"].append(f"{candidate}: " + "; ".join(reasons))
    gate["passed"] = bool(gate["qualifying_models"])
    if gate["passed"]:
        gate["reasons"] = []
    return gate

def walk_forward(rows, folds=4):
    """Pooled out-of-sample comparison. Returns a report dict; see the
    module docstring for the honesty/gate rules."""
    data, leakage, dropped = prepare(rows)
    edges = fold_edges(data, folds)
    scored = {m: [] for m in _MODELS}
    # Promotion comparisons use identical rows for every model; per-model
    # coverage remains visible separately in ``pooled``.
    paired_scored = {m: [] for m in _MODELS}
    fold_reports = []
    paired_games = set()
    scored_games = set()
    for i in range(len(edges) - 1):
        train, test = data[:edges[i]], data[edges[i]:edges[i + 1]]
        if not test:
            continue
        # Leakage guard, asserted not assumed: every train game starts
        # strictly before every test game in this fold.
        assert not train or _time_sort_key(train[-1]["_when"]) <= _time_sort_key(test[0]["_when"]), \
            "train/test time order violated"
        weight = fit_blend_weight(train)
        fold_scored = {m: [] for m in _MODELS}
        fold_paired = {m: [] for m in _MODELS}
        for j, r in enumerate(test):
            scored_games.add(_event_key(r, edges[i] + j))
            p = r["_probs"]
            if p["challenger"] is not None and p["market"] is not None:
                fold_scored["blend"].append(
                    (blend_prob(p["challenger"], p["market"], weight), r["_y"]))
            for m in _MODELS[:3]:
                if p[m] is not None:
                    fold_scored[m].append((p[m], r["_y"]))
            # A row only enters the promotion gate when all three source
            # probabilities exist; blend is then defined on that same row.
            if all(p[m] is not None for m in _MODELS[:3]):
                values = {
                    "current": p["current"],
                    "market": p["market"],
                    "challenger": p["challenger"],
                    "blend": blend_prob(p["challenger"], p["market"], weight),
                }
                for m in _MODELS:
                    fold_paired[m].append((values[m], r["_y"]))
                paired_games.add(_event_key(r, edges[i] + j))
        for m in _MODELS:
            scored[m] += fold_scored[m]
            paired_scored[m] += fold_paired[m]
        fold_reports.append({
            "train_n": len(train), "test_n": len(test),
            "paired_test_n": len(fold_paired["current"]),
            "train_until": train[-1]["_when"] if train else None,
            "test_from": test[0]["_when"], "blend_weight": weight,
            "metrics": {m: metrics(fold_scored[m]) for m in _MODELS},
            "paired_metrics": {m: metrics(fold_paired[m]) for m in _MODELS},
        })
    pooled = {m: metrics(scored[m]) for m in _MODELS}
    paired = {m: metrics(paired_scored[m]) for m in _MODELS}
    test_n = paired["current"]["n"]
    gate = _promotion_gate(paired, test_n, len(paired_games))
    return {
        "rows_in": len(rows or []), "usable": len(data),
        "leakage_dropped": leakage, "unusable_dropped": dropped,
        "folds": fold_reports, "pooled": pooled,
        "promotion_comparison": paired,
        "scored_rows": max((pooled[m]["n"] for m in _MODELS), default=0),
        "test_rows": test_n, "test_games": len(paired_games),
        "scored_games": len(scored_games),
        "sample_strength": ("not meaningful" if test_n < MIN_MEANINGFUL or len(paired_games) < MIN_GAMES
                            else "weak" if test_n < WEAK_SAMPLE else "ok"),
        "promotion_gate": gate,
    }


def walk_forward_by_group(rows, folds=4):
    """Overall + per league/market reports (groups with no test rows
    still report their sample size honestly)."""
    groups = defaultdict(list)
    for r in rows or []:
        groups[(str(r.get("league") or "?"), str(r.get("market") or "?"))].append(r)
    return {
        "overall": walk_forward(rows, folds=folds),
        "by_league_market": {
            f"{league}/{market}": walk_forward(rs, folds=folds)
            for (league, market), rs in sorted(groups.items())},
    }


def report_lines(report):
    """Plain-English summary lines for the app/PR. No accuracy claim
    beyond the out-of-sample numbers themselves."""
    overall = report["overall"] if "overall" in report else report
    lines = []
    if overall["leakage_dropped"]:
        lines.append(f"Dropped {overall['leakage_dropped']} row(s) whose "
                     "features were not known before game time (leakage).")
    pooled = overall["pooled"]
    for m in _MODELS:
        met = pooled[m]
        if met["n"]:
            lines.append(
                f"{m}: log loss {met['log_loss']}, Brier {met['brier']}, "
                f"calibration error {met['ece']} over {met['n']} "
                "out-of-sample rows")
    lines.append(f"Sample: {overall['test_rows']} test rows "
                 f"({overall['sample_strength']}).")
    gate = overall["promotion_gate"]
    if gate["passed"]:
        lines.append("Promotion gate PASSED: challenger/blend beat both "
                     "current model and market out of sample.")
    else:
        lines.append("Promotion gate not passed: "
                     + "; ".join(gate["reasons"]))
    return lines


def main(argv=None):
    """python history_backtest.py rows.json|rows.csv [--folds 4]"""
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("path")
    ap.add_argument("--folds", type=int, default=4)
    args = ap.parse_args(argv)
    with open(args.path) as fh:
        if args.path.endswith(".json"):
            rows = json.load(fh)
        else:
            rows = list(csv.DictReader(fh))
    report = walk_forward_by_group(rows, folds=args.folds)
    for line in report_lines(report):
        print(line)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
