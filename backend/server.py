import asyncio
import math
import re
import time
import logging
import os
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Optional

import httpx
from bson import ObjectId
from dotenv import load_dotenv
from fastapi import APIRouter, FastAPI, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorClient
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from pymongo import ASCENDING, DESCENDING, IndexModel
from starlette.middleware.cors import CORSMiddleware

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]
logger = logging.getLogger(__name__)

INDEXES: dict[str, list[IndexModel]] = {
    "picks": [
        IndexModel([("created_at", DESCENDING)], name="created_at_desc"),
        IndexModel([("league", ASCENDING)], name="league"),
    ],
}


async def ensure_indexes() -> None:
    for collection, models in INDEXES.items():
        for model in models:
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:
                logger.error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)


app = FastAPI()


@app.get("/health", include_in_schema=False)
@app.head("/health", include_in_schema=False)
async def health():
    return {"status": "ok"}


api_router = APIRouter(prefix="/api")

# ---------------------------------------------------------------- Mongo models
PyObjectId = Annotated[str, BeforeValidator(lambda v: str(v) if isinstance(v, ObjectId) else v)]


class BaseDocument(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    id: Optional[PyObjectId] = Field(default=None, alias="_id")

    @classmethod
    def from_mongo(cls, doc: dict):
        return cls.model_validate(doc)

    def to_mongo(self) -> dict:
        data = self.model_dump(by_alias=True, exclude_none=True)
        data.pop("_id", None)
        return data


class PickCreate(BaseModel):
    league: str
    player_id: str
    player_name: str
    team_abbr: str = ""
    headshot: str = ""
    stat_key: str
    stat_label: str
    line: float
    side: str
    probability: float
    opponent_abbr: str = ""
    venue: str = ""
    game_date: str = ""
    event_id: str = ""
    odds: Optional[int] = None


class Pick(BaseDocument, PickCreate):
    status: str = "upcoming"  # upcoming | hit | miss
    actual: Optional[float] = None
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


# ---------------------------------------------------------------- ESPN client
LEAGUES = {
    "nba": "basketball",
    "nhl": "hockey",
    "nfl": "football",
    "mlb": "baseball",
}

# stat_key -> (label, how to compute from the gamelog names); compound stats are sums
MARKETS: dict[str, list[tuple[str, str, list[str]]]] = {
    "nba": [
        ("points", "Points", ["points"]),
        ("threes", "3-Pointers Made", ["threePointFieldGoalsMade-threePointFieldGoalsAttempted"]),
        ("rebounds", "Rebounds", ["totalRebounds"]),
        ("assists", "Assists", ["assists"]),
        ("pra", "Pts + Reb + Ast", ["points", "totalRebounds", "assists"]),
        ("steals", "Steals", ["steals"]),
        ("blocks", "Blocks", ["blocks"]),
        ("turnovers", "Turnovers", ["turnovers"]),
    ],
    "nhl": [
        ("sog", "Shots on Goal", ["shotsTotal"]),
        ("goals", "Goals", ["goals"]),
        ("assists", "Assists", ["assists"]),
        ("points", "Points", ["points"]),
        ("saves", "Saves", ["saves"]),
    ],
    "nfl": [
        ("pass_yds", "Passing Yards", ["passingYards"]),
        ("pass_td", "Passing TDs", ["passingTouchdowns"]),
        ("completions", "Completions", ["completions"]),
        ("rush_yds", "Rushing Yards", ["rushingYards"]),
        ("rush_att", "Rush Attempts", ["rushingAttempts"]),
        ("receptions", "Receptions", ["receptions"]),
        ("rec_yds", "Receiving Yards", ["receivingYards"]),
        ("rec_td", "Receiving TDs", ["receivingTouchdowns"]),
    ],
    "mlb": [
        ("hits", "Hits", ["hits"]),
        ("total_bases", "Total Bases", ["__total_bases"]),
        ("home_runs", "Home Runs", ["homeRuns"]),
        ("rbis", "RBIs", ["RBIs"]),
        ("runs", "Runs", ["runs"]),
        ("strikeouts", "Strikeouts", ["strikeouts"]),
        ("stolen_bases", "Stolen Bases", ["stolenBases"]),
    ],
}

# stats where a normal approximation fits better than Poisson
CONTINUOUS = {"points", "pra", "pass_yds", "rush_yds", "rec_yds", "completions", "saves"}

_cache: dict[str, tuple[float, Any]] = {}
CACHE_TTL = 600
http = httpx.AsyncClient(timeout=15, headers={"User-Agent": "Mozilla/5.0"})


_sem = asyncio.Semaphore(20)


async def espn(url: str, ttl: int = CACHE_TTL) -> Any:
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    r = None
    for attempt in range(2):
        try:
            async with _sem:
                r = await http.get(url)
            break
        except httpx.HTTPError:
            if attempt:
                raise HTTPException(502, "ESPN request timed out")
            await asyncio.sleep(0.5)
    if r.status_code != 200:
        raise HTTPException(502, f"ESPN request failed ({r.status_code})")
    data = r.json()
    _cache[url] = (time.time(), data)
    return data


def check_league(league: str) -> str:
    if league not in LEAGUES:
        raise HTTPException(400, "Unsupported league")
    return LEAGUES[league]


def site(league: str) -> str:
    return f"https://site.api.espn.com/apis/site/v2/sports/{LEAGUES[league]}/{league}"


def common(league: str) -> str:
    return f"https://site.web.api.espn.com/apis/common/v3/sports/{LEAGUES[league]}/{league}"


def to_num(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw)
    if "-" in s and re.match(r"^\d+-\d+$", s):
        s = s.split("-")[0]
    try:
        return float(s)
    except ValueError:
        return None


async def load_gamelog(league: str, pid: str) -> tuple[list[dict], list[str]]:
    """Current + previous season games (regular + postseason), newest first."""
    base = f"{common(league)}/athletes/{pid}/gamelog"
    first = await espn(base)
    season = None
    for f in first.get("filters", []):
        if f.get("name") == "season":
            season = f.get("value")
    docs = [first]
    if season:
        with suppress(Exception):
            docs.append(await espn(f"{base}?season={int(season) - 1}"))
    games: dict[str, dict] = {}
    names_all: list[str] = []
    for d in docs:
        names = d.get("names", [])
        for n in names:
            if n not in names_all:
                names_all.append(n)
        events = d.get("events", {})
        for st in d.get("seasonTypes", []):
            if "preseason" in st.get("displayName", "").lower():
                continue
            for cat in st.get("categories", []):
                for ev in cat.get("events", []):
                    eid = ev.get("eventId")
                    meta = events.get(eid)
                    if not meta or eid in games:
                        continue
                    stats = {n: to_num(v) for n, v in zip(names, ev.get("stats", []))}
                    # skip games the player was listed but didn't really play (all-zero lines, 0 minutes)
                    if not any(v for k, v in stats.items() if "pct" not in k.lower() and "rating" not in k.lower()) \
                            or stats.get("minutes") == 0:
                        continue
                    team_id = str(meta.get("team", {}).get("id", ""))
                    is_home = str(meta.get("homeTeamId")) == team_id if team_id else meta.get("atVs") == "vs"
                    games[eid] = {
                        "event_id": eid,
                        "date": meta.get("gameDate", ""),
                        "opponent_id": str(meta.get("opponent", {}).get("id", "")),
                        "opponent_abbr": meta.get("opponent", {}).get("abbreviation", ""),
                        "home": is_home,
                        "result": meta.get("gameResult", ""),
                        "score": meta.get("score", ""),
                        "stats": stats,
                    }
    ordered = sorted(games.values(), key=lambda g: g["date"], reverse=True)
    return ordered, names_all


def stat_value(league: str, key: str, stats: dict) -> Optional[float]:
    m = next((m for m in MARKETS[league] if m[0] == key), None)
    if not m:
        return None
    if m[2] == ["__total_bases"]:
        h, d, t, hr = (stats.get(k) for k in ("hits", "doubles", "triples", "homeRuns"))
        if h is None:
            return None
        return h + (d or 0) + 2 * (t or 0) + 3 * (hr or 0)
    vals = [stats.get(n) for n in m[2]]
    if any(v is None for v in vals):
        return None
    return float(sum(vals))


def available_markets(league: str, names: list[str]) -> list[dict]:
    out = []
    for key, label, parts in MARKETS[league]:
        if parts == ["__total_bases"]:
            ok = "hits" in names and "homeRuns" in names
        else:
            ok = all(p in names for p in parts)
        if ok:
            out.append({"key": key, "label": label})
    return out


def is_hit(v: float, line: float, side: str) -> bool:
    whole = float(line).is_integer()
    over = v >= line if whole else v > line
    return over if side == "over" else not over


def hit_rate(values: list[float], line: float, side: str) -> Optional[float]:
    if not values:
        return None
    return sum(is_hit(v, line, side) for v in values) / len(values)


def poisson_cdf(k: int, lam: float) -> float:
    if lam <= 0:
        return 1.0
    term, total = math.exp(-lam), 0.0
    for i in range(k + 1):
        if i > 0:
            term *= lam / i
        total += term
    return min(total, 1.0)


def normal_cdf(x: float, mu: float, sd: float) -> float:
    return 0.5 * (1 + math.erf((x - mu) / (sd * math.sqrt(2))))


def model_prob(values: list[float], line: float, side: str, key: str, scale: float = 1.0) -> tuple[float, float]:
    """Exponentially weighted mean -> distribution probability. Returns (prob, projected mean)."""
    weights = [0.9 ** i for i in range(len(values))]
    mu = sum(w * v for w, v in zip(weights, values)) / sum(weights)
    whole = float(line).is_integer()
    if key in CONTINUOUS:
        var = sum(w * (v - mu) ** 2 for w, v in zip(weights, values)) / sum(weights)
        sd = max(math.sqrt(var), 1.0) * scale
        mu *= scale
        threshold = line - 0.5 if whole else line
        p_over = 1 - normal_cdf(threshold, mu, sd)
    else:
        mu *= scale
        k = int(math.ceil(line)) if whole else int(math.floor(line)) + 1  # need >= k
        p_over = 1 - poisson_cdf(k - 1, mu)
    p = p_over if side == "over" else 1 - p_over
    return p, mu


def athlete_id_from_injury(inj: dict) -> str:
    for link in inj.get("athlete", {}).get("links", []):
        m = re.search(r"/id/(\d+)", link.get("href", ""))
        if m:
            return m.group(1)
    return ""


async def team_injuries(league: str) -> dict[str, list[dict]]:
    with suppress(Exception):
        data = await espn(f"{site(league)}/injuries")
        out: dict[str, list[dict]] = {}
        for team in data.get("injuries", []):
            out[str(team.get("id"))] = [
                {
                    "athlete_id": athlete_id_from_injury(i),
                    "name": i.get("athlete", {}).get("displayName", ""),
                    "status": i.get("status", ""),
                    "comment": i.get("shortComment", ""),
                }
                for i in team.get("injuries", [])
            ]
        return out
    return {}


async def next_game(league: str, team_id: str) -> Optional[dict]:
    if not team_id:
        return None
    with suppress(Exception):
        data = await espn(f"{site(league)}/teams/{team_id}/schedule")
        now = datetime.now(timezone.utc).isoformat()
        for ev in data.get("events", []):
            comp = ev.get("competitions", [{}])[0]
            if comp.get("status", {}).get("type", {}).get("completed"):
                continue
            if ev.get("date", "") < now[:10]:
                continue
            mine = next((c for c in comp.get("competitors", []) if str(c.get("team", {}).get("id")) == team_id), None)
            opp = next((c for c in comp.get("competitors", []) if str(c.get("team", {}).get("id")) != team_id), None)
            if not mine or not opp:
                continue
            return {
                "event_id": ev.get("id"),
                "date": ev.get("date"),
                "name": ev.get("name"),
                "venue": mine.get("homeAway"),
                "opponent_id": str(opp["team"]["id"]),
                "opponent_abbr": opp["team"].get("abbreviation", ""),
                "opponent_name": opp["team"].get("displayName", ""),
            }
    return None


# ---------------------------------------------------------------- Routes
@api_router.get("/")
async def root():
    return {"message": "PropEdge API"}


@api_router.get("/players/search")
async def search_players(league: str, q: str = Query(..., min_length=2)):
    check_league(league)
    data = await espn(f"https://site.web.api.espn.com/apis/common/v3/search?query={q}&limit=40&type=player")
    out = []
    for it in data.get("items", []):
        if it.get("league") != league and it.get("defaultLeagueSlug") != league:
            continue
        team = (it.get("teamRelationships") or [{}])[0].get("core", {})
        out.append({
            "id": it.get("id"),
            "name": it.get("displayName"),
            "team_abbr": team.get("abbreviation", ""),
            "team_name": team.get("displayName", ""),
            "position": it.get("position", {}).get("abbreviation", ""),
            "headshot": (it.get("headshot") or {}).get("href", ""),
            "active": it.get("isActive", True),
        })
    return out[:20]


@api_router.get("/teams/{league}")
async def list_teams(league: str):
    check_league(league)
    data = await espn(f"{site(league)}/teams")
    teams = data.get("sports", [{}])[0].get("leagues", [{}])[0].get("teams", [])
    return sorted(
        [{"id": str(t["team"]["id"]), "abbr": t["team"].get("abbreviation", ""), "name": t["team"].get("displayName", "")} for t in teams],
        key=lambda t: t["name"],
    )


@api_router.get("/players/{league}/{pid}")
async def player_profile(league: str, pid: str):
    check_league(league)
    a = (await espn(f"{common(league)}/athletes/{pid}")).get("athlete", {})
    team = a.get("team") or {}
    team_id = str(team.get("id", ""))
    (games, names), game = await asyncio.gather(load_gamelog(league, pid), next_game(league, team_id))
    inj = (a.get("injuries") or [{}])[0]
    return {
        "id": pid,
        "name": a.get("displayName"),
        "team_id": team_id,
        "team_abbr": team.get("abbreviation", ""),
        "team_name": team.get("displayName", ""),
        "position": (a.get("position") or {}).get("abbreviation", ""),
        "headshot": (a.get("headshot") or {}).get("href", ""),
        "jersey": a.get("jersey", ""),
        "injury": {"status": inj.get("status"), "comment": inj.get("shortComment", "")} if inj.get("status") else None,
        "next_game": game,
        "markets": available_markets(league, names),
        "games_found": len(games),
    }


class AnalyzeRequest(BaseModel):
    league: str
    player_id: str
    stat_key: str
    line: float = Field(ge=0)
    side: str = Field(pattern="^(over|under)$")
    venue: Optional[str] = Field(default=None, pattern="^(home|away)$")
    opponent_id: Optional[str] = None
    odds: Optional[int] = None


def check_row(key, label, prob, n, weight, detail, avg=None):
    return {"key": key, "label": label, "probability": None if prob is None else round(prob * 100, 1),
            "sample": n, "weight": weight, "detail": detail, "average": None if avg is None else round(avg, 2)}


@api_router.post("/analyze")
async def analyze(req: AnalyzeRequest):
    check_league(req.league)
    a = (await espn(f"{common(req.league)}/athletes/{req.player_id}")).get("athlete", {})
    team_id = str((a.get("team") or {}).get("id", ""))
    (games, _), injuries, game = await asyncio.gather(
        load_gamelog(req.league, req.player_id), team_injuries(req.league), next_game(req.league, team_id)
    )
    return await compute_prop(req, a, games, injuries, game)


async def compute_prop(req: AnalyzeRequest, a: dict, games: list[dict], injuries: dict, game: Optional[dict]) -> dict:
    league = req.league
    team_id = str((a.get("team") or {}).get("id", ""))
    rows = []
    for g in games:
        v = stat_value(league, req.stat_key, g["stats"])
        if v is not None:
            rows.append({**g, "value": v})
    if len(rows) < 3:
        raise HTTPException(422, "Not enough game data for this player and stat")

    venue = req.venue or (game or {}).get("venue")
    opp_id = req.opponent_id or (game or {}).get("opponent_id")
    vals = [r["value"] for r in rows]
    season_vals = vals[: min(len(vals), 82)]
    checks = []
    blend: list[tuple[float, float]] = []

    def add(key, label, sub, base_w, shrink, detail):
        if not sub:
            checks.append(check_row(key, label, None, 0, 0, "No games in sample"))
            return
        p = hit_rate(sub, req.line, req.side)
        w = base_w * len(sub) / (len(sub) + shrink)
        blend.append((p, w))
        checks.append(check_row(key, label, p, len(sub), round(w, 3), detail, sum(sub) / len(sub)))

    p_model, mu = model_prob(vals[:20], req.line, req.side, req.stat_key)
    blend.append((p_model, 0.30))
    checks.append(check_row("projection", "Weighted projection", p_model, min(len(vals), 20), 0.30,
                            f"Recency-weighted projection of {mu:.1f}", mu))
    add("last5", "Last 5 games", vals[:5], 0.12, 2, "Short-term form")
    add("last10", "Last 10 games", vals[:10], 0.18, 3, "Recent form")
    add("season", "Season + last season", season_vals, 0.12, 5, "Full sample hit rate")
    if venue:
        sub = [r["value"] for r in rows if r["home"] == (venue == "home")][:20]
        add("venue", f"{'Home' if venue == 'home' else 'Away'} games", sub, 0.16, 4, f"Split for upcoming {venue} game")
    else:
        checks.append(check_row("venue", "Home / Away split", None, 0, 0, "No upcoming game venue set"))
    if opp_id:
        sub_rows = [r for r in rows if r["opponent_id"] == str(opp_id)]
        opp_abbr = sub_rows[0]["opponent_abbr"] if sub_rows else (game or {}).get("opponent_abbr", "")
        add("opponent", f"vs {opp_abbr or 'opponent'}", [r["value"] for r in sub_rows][:10], 0.12, 2,
            "Head-to-head history (last 2 seasons)")
    else:
        checks.append(check_row("opponent", "vs Opponent", None, 0, 0, "No opponent set"))

    if opp_id:
        group = position_group(league, (a.get("position") or {}).get("abbreviation", ""))
        dfn = await defense_factor(league, str(opp_id), group, req.stat_key)
        if dfn:
            factor = dfn["factor"]
            scale = 1 + 0.6 * (factor - 1)  # dampened
            p_def, _ = model_prob(vals[:20], req.line, req.side, req.stat_key, scale)
            blend.append((p_def, 0.18))
            pct = (factor - 1) * 100
            checks.append(check_row(
                "defense", f"{dfn['opponent_abbr']} defense vs {GROUP_LABEL.get(group, 'position')}", p_def, dfn["games"], 0.18,
                f"Allows {abs(pct):.0f}% {'more' if pct >= 0 else 'less'} than league avg ({dfn['allowed']:.1f} vs {dfn['baseline']:.1f}/gm)",
                dfn["allowed"]))
        else:
            checks.append(check_row("defense", "Defense matchup", None, 0, 0, "Not enough recent box scores"))

    total_w = sum(w for _, w in blend)
    prob = sum(p * w for p, w in blend) / total_w

    # Injury adjustments
    adj, notes = 0.0, []
    own = (a.get("injuries") or [{}])[0].get("status")
    if own:
        s = own.lower()
        if s == "out":
            notes.append({"type": "self", "text": "Player listed OUT — prop likely voided; % assumes he plays", "impact": "void risk"})
        elif "doubtful" in s:
            prob *= 0.55
            notes.append({"type": "self", "text": "Player listed Doubtful", "impact": "-45% relative"})
        else:
            prob *= 0.92
            notes.append({"type": "self", "text": f"Player listed {own}", "impact": "-8% relative"})
    direction = 1 if req.side == "over" else -1
    mates_out = [i for i in injuries.get(team_id, []) if i["status"].lower() == "out" and i["athlete_id"] != req.player_id]
    if mates_out:
        boost = min(0.015 * len(mates_out), 0.06) * direction
        adj += boost
        notes.append({"type": "team", "text": f"{len(mates_out)} teammate(s) out: " + ", ".join(m["name"] for m in mates_out[:4]),
                      "impact": f"{boost * 100:+.1f}% (more usage)"})
    if opp_id:
        opp_out = [i for i in injuries.get(str(opp_id), []) if i["status"].lower() == "out"]
        if opp_out:
            boost = min(0.01 * len(opp_out), 0.04) * direction
            adj += boost
            notes.append({"type": "opponent", "text": f"{len(opp_out)} opponent player(s) out: " + ", ".join(m["name"] for m in opp_out[:4]),
                          "impact": f"{boost * 100:+.1f}% (weaker opponent)"})
    prob = max(0.01, min(0.99, prob + adj))
    checks.append(check_row("injuries", "Injury report", None, len(notes), 0,
                            "; ".join(n["text"] for n in notes) if notes else "No relevant injuries"))

    implied = edge = None
    if req.odds:
        o = req.odds
        implied = 100 / (o + 100) if o > 0 else -o / (-o + 100)
        # Role-change guard: a book line far from the player's history usually means the market knows
        # something the logs don't (new starter, injury return). Lean toward the market in that case.
        dev = abs(req.line - mu) / max(req.line, mu, 1)
        if dev > 0.35:
            w = min(0.85, dev)
            prob = prob * (1 - w) + implied * w
            notes.append({"type": "market", "text": f"Line is far from his recent average ({mu:.1f}) — likely role change",
                          "impact": f"blended {w * 100:.0f}% toward the book"})
        edge = round((prob - implied) * 100, 1)
        implied = round(implied * 100, 1)

    confidence = "High" if len(rows) >= 25 and total_w > 0.85 else "Medium" if len(rows) >= 10 else "Low"
    label = next(m[1] for m in MARKETS[league] if m[0] == req.stat_key)
    return {
        "probability": round(prob * 100, 1),
        "fair_odds": (round(-100 * prob / (1 - prob)) if prob >= 0.5 else round(100 * (1 - prob) / prob)) if 0 < prob < 1 else None,
        "projection": round(mu, 2),
        "stat_label": label,
        "line": req.line,
        "side": req.side,
        "venue": venue,
        "opponent_id": opp_id,
        "next_game": game,
        "confidence": confidence,
        "player_status": own,
        "implied": implied,
        "edge": edge,
        "checks": checks,
        "injury_notes": notes,
        "game_log": [
            {"event_id": r["event_id"], "date": r["date"], "opponent": r["opponent_abbr"], "home": r["home"],
             "value": r["value"], "hit": is_hit(r["value"], req.line, req.side), "result": r["result"]}
            for r in rows[:15]
        ],
    }


# ---------------------------------------------------------------- Defense matchup
GROUP_LABEL = {"G": "guards", "F": "forwards", "C": "centers", "D": "defensemen", "GK": "goalies",
               "ALL": "offense", "B": "hitters", "P": "pitchers"}
BOX_RENAME = {"rebounds": "totalRebounds", "completions/passingAttempts": "completions"}
LONG_TTL = 6 * 3600


def position_group(league: str, pos: str) -> str:
    pos = (pos or "").upper()
    if league == "nba":
        return "C" if pos == "C" else "F" if "F" in pos else "G"
    if league == "nhl":
        return "GK" if pos == "G" else "D" if pos == "D" else "F"
    if league == "mlb":
        return "P" if pos in ("P", "SP", "RP") else "B"
    return "ALL"


def box_lines(league: str, summary: dict) -> list[tuple[str, str, dict]]:
    """(team_id, group, stats) for each player in a box score, using gamelog stat names."""
    out: dict[tuple[str, str], tuple[str, str, dict]] = {}
    for team in summary.get("boxscore", {}).get("players", []):
        tid = str(team.get("team", {}).get("id", ""))
        for cat in team.get("statistics", []):
            keys = cat.get("keys") or cat.get("names") or []
            cname = (cat.get("name") or "").lower()
            for ath in cat.get("athletes", []):
                aid = str(ath.get("athlete", {}).get("id", ""))
                if not ath.get("stats"):
                    continue
                if league == "nhl":
                    group = {"forwards": "F", "defenses": "D", "goalies": "GK"}.get(cname)
                    if not group:
                        continue
                elif league == "mlb":
                    group = "P" if "pitch" in cname else "B"
                elif league == "nba":
                    group = position_group("nba", ath.get("athlete", {}).get("position", {}).get("abbreviation", ""))
                else:
                    group = "ALL"
                entry = out.setdefault((tid, aid + group), (tid, group, {}))
                for k, v in zip(keys, ath["stats"]):
                    name = BOX_RENAME.get(k, k)
                    val = to_num(str(v).split("/")[0]) if "/" in str(v) else to_num(v)
                    entry[2][name] = val
    rows = list(out.values())
    for _, _, st in rows:
        if league == "nhl" and "goals" in st and "assists" in st and st.get("points") is None:
            st["points"] = (st["goals"] or 0) + (st["assists"] or 0)
    return rows


def allowed_totals(league: str, summary: dict, defending_team: Optional[str], group: str, stat_key: str) -> list[float]:
    """Per team-game totals of the stat produced by `group` players. If defending_team is set, only
    the side facing that team; otherwise both sides (league baseline)."""
    totals: dict[str, float] = {}
    for tid, g, st in box_lines(league, summary):
        if g != group or (defending_team and tid == defending_team):
            continue
        v = stat_value(league, stat_key, st)
        if v is not None:
            totals[tid] = totals.get(tid, 0) + v
    return list(totals.values())


async def summary(league: str, eid: str) -> dict:
    return await espn(f"{site(league)}/summary?event={eid}", ttl=LONG_TTL)


async def recent_league_events(league: str) -> list[str]:
    now = time.time()
    days = 14 if league == "nfl" else 4
    stamps = [datetime.fromtimestamp(now - d * 86400, tz=timezone.utc) for d in range(1, days + 1)]
    boards = await asyncio.gather(*(espn(f"{site(league)}/scoreboard?dates={d:%Y%m%d}", ttl=LONG_TTL) for d in stamps),
                                  return_exceptions=True)
    done = [e["id"] for b in boards if isinstance(b, dict) for e in b.get("events", [])
            if e.get("status", {}).get("type", {}).get("completed")]
    return done[:24]


async def team_recent_events(league: str, team_id: str, n: int = 6) -> list[str]:
    with suppress(Exception):
        data = await espn(f"{site(league)}/teams/{team_id}/schedule", ttl=LONG_TTL)
        done = [e["id"] for e in data.get("events", [])
                if e.get("competitions", [{}])[0].get("status", {}).get("type", {}).get("completed")]
        return done[-n:]
    return []


_defense_cache: dict[str, tuple[float, Optional[dict]]] = {}


async def defense_factor(league: str, opp_id: str, group: str, stat_key: str) -> Optional[dict]:
    key = f"{league}:{opp_id}:{group}:{stat_key}"
    hit = _defense_cache.get(key)
    if hit and time.time() - hit[0] < LONG_TTL:
        return hit[1]
    result = None
    with suppress(Exception):
        opp_events, league_events = await asyncio.gather(team_recent_events(league, opp_id), recent_league_events(league))
        opp_sums = await asyncio.gather(*(summary(league, e) for e in opp_events), return_exceptions=True)
        lg_sums = await asyncio.gather(*(summary(league, e) for e in league_events), return_exceptions=True)
        allowed = [v for s in opp_sums if isinstance(s, dict) for v in allowed_totals(league, s, opp_id, group, stat_key)]
        base = [v for s in lg_sums if isinstance(s, dict) for v in allowed_totals(league, s, None, group, stat_key)]
        if len(allowed) >= 3 and len(base) >= 6 and sum(base) > 0:
            a_avg, b_avg = sum(allowed) / len(allowed), sum(base) / len(base)
            abbr = ""
            for s in opp_sums:
                if isinstance(s, dict):
                    for t in s.get("boxscore", {}).get("teams", []):
                        if str(t.get("team", {}).get("id")) == opp_id:
                            abbr = t["team"].get("abbreviation", "")
                    if abbr:
                        break
            result = {"factor": max(0.6, min(1.5, a_avg / b_avg)), "allowed": a_avg, "baseline": b_avg,
                      "games": len(allowed), "opponent_abbr": abbr or "Opp"}
    _defense_cache[key] = (time.time(), result)
    return result


# ---------------------------------------------------------------- Today's slate (DraftKings lines via ESPN)
BOOK_TYPES: dict[str, dict[str, str]] = {
    "nba": {"points": "points", "assists": "assists", "rebounds": "rebounds", "3-point field goals": "threes",
            "steals": "steals", "blocks": "blocks", "points, rebounds, and assists": "pra", "turnovers": "turnovers"},
    "nhl": {"shots on goal": "sog", "goals": "goals", "assists": "assists", "points": "points", "saves": "saves",
            "goaltender saves": "saves"},
    "nfl": {"passing yards": "pass_yds", "passing touchdowns": "pass_td", "pass completions": "completions",
            "rushing yards": "rush_yds", "carries": "rush_att", "receptions": "receptions", "receiving yards": "rec_yds"},
    "mlb": {"hits": "hits", "total bases": "total_bases", "home runs": "home_runs", "rbis": "rbis", "runs": "runs",
            "runs batted in": "rbis", "strikeouts": "strikeouts", "pitcher strikeouts": "strikeouts", "stolen bases": "stolen_bases"},
}
_slates: dict[str, dict] = {}
SLATE_TTL = 20 * 60


def book_key(league: str, type_name: str) -> Optional[str]:
    n = type_name.lower().replace("(incl. overtime)", "").strip()
    if n.startswith("player "):
        n = n[7:]
    if not n.startswith("total "):
        return None
    return BOOK_TYPES[league].get(n[6:].strip())


def american(v: Any) -> Optional[int]:
    with suppress(Exception):
        return int(float(str(v).replace("+", "")))
    return None


async def event_props(league: str, eid: str) -> list[dict]:
    base = f"https://sports.core.api.espn.com/v2/sports/{LEAGUES[league]}/leagues/{league}/events/{eid}/competitions/{eid}/odds/100/propBets?lang=en&region=us&limit=1000"
    items: list[dict] = []
    with suppress(Exception):
        first = await espn(base)
        items = list(first.get("items", []))
        for page in range(2, min(first.get("pageCount", 1), 4) + 1):
            with suppress(Exception):
                items += (await espn(f"{base}&page={page}")).get("items", [])
    grouped: dict[tuple[str, str, float], list[int]] = {}
    for it in items:
        ref = (it.get("athlete") or {}).get("$ref", "")
        m = re.search(r"/athletes/(\d+)", ref)
        key = book_key(league, (it.get("type") or {}).get("name", ""))
        odds = american(((it.get("odds") or {}).get("american") or {}).get("value"))
        line = ((it.get("current") or {}).get("target") or {}).get("value")
        if not m or not key or line is None:
            continue
        grouped.setdefault((m.group(1), key, float(line)), []).append(odds)
    # ESPN lists the over price first and the under price second for each line.
    # When the book hasn't posted prices yet, assume the standard -110 / -110.
    out = []
    for (pid, k, ln), o in grouped.items():
        est = all(x is None for x in o)
        over = -110 if est else o[0]
        under = -110 if est else (o[1] if len(o) > 1 else None)
        out.append({"player_id": pid, "stat_key": k, "line": ln, "over": over, "under": under, "estimated": est})
    return out


def implied_prob(o: int) -> float:
    return 100 / (o + 100) if o > 0 else -o / (-o + 100)


async def build_slate(league: str) -> None:
    state = _slates[league]
    try:
        now = datetime.now(timezone.utc)
        board = await espn(f"{site(league)}/scoreboard", ttl=300)
        events = [e for e in board.get("events", []) if e.get("status", {}).get("type", {}).get("state") == "pre"]
        if not events:
            days = [datetime.fromtimestamp(now.timestamp() + d * 86400, tz=timezone.utc) for d in (1, 2)]
            for d in days:
                later = await espn(f"{site(league)}/scoreboard?dates={d:%Y%m%d}", ttl=300)
                events = [e for e in later.get("events", []) if e.get("status", {}).get("type", {}).get("state") == "pre"]
                if events:
                    break
        games, ctx = [], {}
        for e in events[:15]:
            comps = e.get("competitions", [{}])[0].get("competitors", [])
            teams = {c.get("homeAway"): c.get("team", {}) for c in comps}
            if "home" not in teams or "away" not in teams:
                continue
            games.append({"event_id": e["id"], "name": e.get("shortName") or e.get("name"), "date": e.get("date")})
            for side, other in (("home", "away"), ("away", "home")):
                ctx[(e["id"], str(teams[side].get("id")))] = {
                    "event_id": e["id"], "date": e.get("date"), "name": e.get("name"), "venue": side,
                    "opponent_id": str(teams[other].get("id")), "opponent_abbr": teams[other].get("abbreviation", ""),
                    "opponent_name": teams[other].get("displayName", ""),
                }
        state["games"] = games
        prop_lists = await asyncio.gather(*(event_props(league, g["event_id"]) for g in games))
        props = [{**p, "event_id": g["event_id"]} for g, pl in zip(games, prop_lists) for p in pl]
        state["total"] = len(props)
        injuries = await team_injuries(league)
        out: list[dict] = state["props"]  # filled progressively so the app can show early results

        async def run(p: dict):
            try:
                a = (await espn(f"{common(league)}/athletes/{p['player_id']}")).get("athlete", {})
                team_id = str((a.get("team") or {}).get("id", ""))
                game = ctx.get((p["event_id"], team_id))
                if not game:
                    return
                glog, _ = await load_gamelog(league, p["player_id"])
                best = None
                for side in ("over", "under"):
                    price = p[side]
                    if price is None:
                        continue
                    req = AnalyzeRequest(league=league, player_id=p["player_id"], stat_key=p["stat_key"], line=p["line"],
                                         side=side, venue=game["venue"], opponent_id=game["opponent_id"], odds=price)
                    r = await compute_prop(req, a, glog, injuries, game)
                    if best is None or (r["edge"] if r["edge"] is not None else -999) > (best["edge"] if best["edge"] is not None else -999):
                        best = {**r, "odds": price}
                if best and best["confidence"] != "Low" and (a.get("injuries") or [{}])[0].get("status", "").lower() != "out":
                    out.append({
                        "player_id": p["player_id"], "name": a.get("displayName"), "team_abbr": (a.get("team") or {}).get("abbreviation", ""),
                        "headshot": (a.get("headshot") or {}).get("href", ""), "position": (a.get("position") or {}).get("abbreviation", ""),
                        "stat_key": p["stat_key"], "stat_label": best["stat_label"], "line": p["line"], "side": best["side"],
                        "odds": best["odds"], "implied": best["implied"], "probability": best["probability"], "edge": best["edge"],
                        "projection": best["projection"], "confidence": best["confidence"], "event_id": p["event_id"],
                        "game_date": game["date"], "venue": game["venue"], "opponent_abbr": game["opponent_abbr"],
                        "opponent_id": game["opponent_id"], "player_status": best["player_status"],
                        "odds_estimated": p["estimated"],
                    })
            except Exception as exc:  # one bad player must not sink the slate
                logger.info("slate skip %s: %s", p.get("player_id"), exc)
            finally:
                state["done"] += 1

        await asyncio.gather(*(run(p) for p in props))
        out.sort(key=lambda r: r["edge"] if r["edge"] is not None else -999, reverse=True)
        state.update(props=out, status="ready", updated_at=datetime.now(timezone.utc).isoformat())
    except Exception as exc:
        logger.error("slate build failed %s: %r", league, exc)
        state.update(status="error", error=repr(exc))


@api_router.get("/slate/{league}")
async def get_slate(league: str, refresh: bool = False):
    check_league(league)
    state = _slates.get(league)
    stale = not state or state["status"] == "error" or (state["status"] != "building" and time.time() - state["started"] > SLATE_TTL)
    if refresh and state and state["status"] != "building":
        stale = True
    if stale:
        state = {"status": "building", "started": time.time(), "done": 0, "total": 0, "props": [], "games": [], "updated_at": None}
        _slates[league] = state
        asyncio.create_task(build_slate(league))
    props = sorted(state["props"], key=lambda r: r["edge"] if r["edge"] is not None else -999, reverse=True)
    return {**{k: v for k, v in state.items() if k not in ("started", "props")}, "props": props}


@api_router.post("/picks", response_model=Pick, response_model_by_alias=False)
async def create_pick(body: PickCreate):
    pick = Pick(**body.model_dump())
    res = await db.picks.insert_one(pick.to_mongo())
    pick.id = str(res.inserted_id)
    return pick


async def settle(pick: Pick) -> Pick:
    if pick.status != "upcoming" or not pick.event_id:
        return pick
    with suppress(Exception):
        games, _ = await load_gamelog(pick.league, pick.player_id)
        g = next((g for g in games if g["event_id"] == pick.event_id), None)
        if g:
            v = stat_value(pick.league, pick.stat_key, g["stats"])
            if v is not None:
                pick.actual = v
                pick.status = "hit" if is_hit(v, pick.line, pick.side) else "miss"
                await db.picks.update_one({"_id": ObjectId(pick.id)}, {"$set": {"status": pick.status, "actual": v}})
    return pick


@api_router.get("/picks", response_model=list[Pick], response_model_by_alias=False)
async def list_picks():
    docs = await db.picks.find().sort("created_at", -1).to_list(200)
    picks = [Pick.from_mongo(d) for d in docs]
    return await asyncio.gather(*(settle(p) for p in picks))


@api_router.delete("/picks/{pick_id}")
async def delete_pick(pick_id: str):
    if not ObjectId.is_valid(pick_id):
        raise HTTPException(400, "Invalid id")
    res = await db.picks.delete_one({"_id": ObjectId(pick_id)})
    if not res.deleted_count:
        raise HTTPException(404, "Pick not found")
    return {"ok": True}


app.include_router(api_router)
app.add_middleware(CORSMiddleware, allow_credentials=True, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")


@app.on_event("startup")
async def start_index_build():
    app.state.index_task = asyncio.create_task(ensure_indexes())


@app.on_event("shutdown")
async def shutdown_db_client():
    app.state.index_task.cancel()
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    await http.aclose()
    client.close()
