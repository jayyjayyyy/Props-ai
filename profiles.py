"""Check profiles. Justin's is the default: hard pass/fail, Kalshi ask after fees.

Head-to-head default is 55% (the old bar was 34%, which a 1-for-3 record clears).
55% means the stat has actually beaten this opponent more often than not. With two
games that requires both; with three it requires two. Fewer than two meetings do
not block the pick — there is nothing to judge — and the threshold is a setting.
"""

JUSTIN = {
    "id": "justin",
    "label": "Justin",
    "player_min_prob": 0.70,
    "l5_min": 0.60,
    "l10_min": 0.55,
    "season_min": 0.50,
    "h2h_min": 0.55,
    "h2h_min_n": 2,
    "l5_min_n": 4,
    "l10_min_n": 8,
    "season_min_n": 10,
    "def_rank_fail": 10,
    "no_nba_threes": True,
    "no_baby_lines": True,
    "baby_line": 0.5,
    "nhl_player_props": False,
    "nhl_ml_goalies": True,
    "return_miss_min": 3,
    "return_since_max": 1,
    "thin_contracts": 100,
    "kelly_frac": 0.25,
    "max_units": 2.0,
    "game_cap": 3.0,
    "day_cap": 8.0,
    "depth_fraction": 0.25,
    "unit_dollars": 10.0,
    # Accuracy-pack PLAY safeguards. Ages are absolute, not relative to the
    # freshest quote on an otherwise stale board.
    "ev_margin": 0.02,
    "books_clear_price": True,   # the books' own no-vig chance must clear the price (core.books_clear_price)
    "play_window_hours": 3.0,    # a board pulled earlier than this before tip waits (core.early_board_note)
    "min_lean_pp": 2.5,          # shipped chance must beat the market anchor by this many points (gates "lean")
    "max_ask_age_min": 45,
    "max_board_age_min": 60,
    "max_quote_age_min": 60,
    "max_injury_age_min": 60,
    "depth_unknown_max_units": 0.25,
    "star_minutes": {"NBA": 30, "NCAAB": 30, "NHL": 18, "NFL": 0.6},
    "mate_minutes": {"NBA": 24, "NCAAB": 24, "NHL": 16, "NFL": 0.4},
}

STANDARD = {
    "id": "standard",
    "label": "Standard",
    "player_min_prob": 0.0,
    "l5_min": 0.0,
    "l10_min": 0.0,
    "season_min": 0.0,
    "h2h_min": 0.34,
    "h2h_min_n": 2,
    "l5_min_n": 4,
    "l10_min_n": 8,
    "season_min_n": 10,
    "def_rank_fail": 10,
    "no_nba_threes": False,
    "no_baby_lines": False,
    "baby_line": 0.5,
    "nhl_player_props": True,
    "nhl_ml_goalies": True,
    "return_miss_min": 3,
    "return_since_max": 1,
    "thin_contracts": 100,
    "kelly_frac": 0.25,
    "max_units": 2.0,
    "game_cap": 6.0,
    "day_cap": 20.0,
    "depth_fraction": 1.0,
    "unit_dollars": 10.0,
    "ev_margin": 0.0,
    "books_clear_price": True,
    "play_window_hours": 3.0,
    "min_lean_pp": 2.5,
    "max_ask_age_min": None,
    "max_board_age_min": None,
    "max_quote_age_min": None,
    "max_injury_age_min": None,
    "depth_unknown_max_units": None,
    "star_minutes": JUSTIN["star_minutes"],
    "mate_minutes": JUSTIN["mate_minutes"],
}

PROFILES = {"justin": JUSTIN, "standard": STANDARD}
DEFAULT = "justin"


def get(name):
    return dict(PROFILES.get(name or DEFAULT, JUSTIN))
