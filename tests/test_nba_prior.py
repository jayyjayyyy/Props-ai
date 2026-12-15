"""NBA prior importer: messy/clean headers, rates, dedupe, shrinkage. No network,
small inline fixture only -- the full seed CSV is exercised via load stats."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import nba_prior as np_  # noqa: E402

MESSY = (
    '"Name () (521)","Team () (521)","Pos () (521)","Player Ranking 2025  (Calculated)",'
    '"G (2025) (582)","Points / GP  (Calculated)","Pts (2025) (582)","Assists (2025) (582)",'
    '"REB (2025) (582)","2FGM (2025) (582)","FTM (2025) (582)","FGM (2025) (582)",'
    '"3FGM (2025) (582)","2FGA (2025) (582)","FGA (2025) (582)","FTA (2025) (582)",'
    '"3FGA (2025) (582)","Turnovers (2025) (582)","STL (2025) (582)",'
    '"Player Rank / GP 2025  (Calculated)"\n'
    '"Marcus Smart","Houston Rockets","SG",1.958,62,9.339,579,185,172,91,106,188,97,'
    '183,476,129,293,92,87,0.0316\n'
    '"Tim Hardaway Jr.","Miami Heat","SF",1.496,80,13.488,1079,108,206,124,159,348,224,'
    '229,779,196,550,43,42,0.0187\n'
    '"Zero Games","Nowhere","G",0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0\n'
    '"Marcus Smart","Houston Rockets","SG",0.5,10,5.0,50,20,20,10,5,15,5,20,40,10,20,5,5,0.05\n'
    '"","No Name","G",0,10,1,10,1,1,1,1,2,1,2,4,2,2,1,1,0\n'
)


def _load(text):
    with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
        f.write(text)
        path = f.name
    try:
        return np_.load_prior_with_stats(path)
    finally:
        os.unlink(path)


def test_messy_header_rates_and_shooting():
    priors, stats = _load(MESSY)
    assert stats == {"rows": 5, "kept": 2, "skipped_unusable": 2,
                     "duplicates_dropped": 1, "thin_sample_le10g": 0}
    smart = priors["marcus smart"]  # duplicate kept the 62-game row, not the 10-game one
    assert smart["games"] == 62 and smart["team"] == "Houston Rockets"
    assert abs(smart["per_game"]["Points"] - 579 / 62) < 1e-3
    assert abs(smart["per_game"]["3PM"] - 97 / 62) < 1e-3
    assert abs(smart["per_game"]["Pts+Reb+Ast"] - (579 + 172 + 185) / 62) < 1e-3
    assert "Blocks" not in smart["per_game"]  # not in source: absent, not zero
    assert abs(smart["shooting"]["fg3_pct"] - 97 / 293) < 1e-3
    assert abs(smart["shooting"]["ft_pct"] - 106 / 129) < 1e-3
    assert abs(smart["shooting"]["efg_pct"] - (188 + 48.5) / 476) < 1e-3
    assert priors["tim hardaway"]["player_name"] == "Tim Hardaway Jr."  # suffix-stripped key


def test_shrinkage_decays_with_current_games_and_thin_prior():
    assert np_.prior_strength(82) == np_.PRIOR_STRENGTH
    assert np_.prior_strength(25) == np_.PRIOR_STRENGTH / 2
    assert np_.prior_weight(62, 0) == 1.0
    w10, w30, w82 = (np_.prior_weight(62, n) for n in (10, 30, 82))
    assert w10 == 0.5 and 0.2 < w30 < 0.3 and 0.05 < w82 < 0.15
    assert np_.prior_weight(5, 10) < np_.prior_weight(62, 10)  # thin prior, less say
    assert np_.blend(10.0, 20.0, prior_games=62, current_games=10) == 15.0
    assert np_.blend(10.0, None, prior_games=62, current_games=0) == 10.0
    assert np_.blend(None, 20.0, prior_games=62, current_games=10) == 20.0


def test_prior_for_and_match_rate():
    priors, _ = _load(MESSY)
    rate, w = np_.prior_for(priors, "Marcus Smart", "Points",
                            current_games=10, current_rate=12.0)
    assert w == 0.5 and abs(rate - (579 / 62 + 12.0) / 2) < 1e-3
    assert np_.prior_for(priors, "Nobody Here", "Points", 10, 12.0) == (12.0, 0.0)
    assert np_.prior_for(priors, "Marcus Smart", "Blocks", 10, 1.0) == (1.0, 0.0)
    m = np_.match_rate(priors, ["Marcus Smart", "Tim Hardaway Jr.", "Rookie One"])
    assert m["known"] == 3 and m["known_with_prior"] == 2
    assert m["prior_match_rate"] == 1.0


def test_upsert_shape():
    priors, _ = _load(MESSY)
    writes = []
    n = np_.upsert_priors(priors, upsert=lambda t, rows, c: writes.append((t, rows, c)))
    assert n == 2
    table, rows, conflict = writes[0]
    assert table == "props_player_priors" and conflict == "league,season,player_key"
    assert {r["player_key"] for r in rows} == {"marcus smart", "tim hardaway"}
    assert all(r["season"] == 2025 and r["league"] == "NBA" for r in rows)


def test_committed_seed_csv_loads_clean():
    priors, stats = np_.load_prior_with_stats()
    assert stats["rows"] == 591 and stats["kept"] == 591
    assert stats["skipped_unusable"] == 0 and stats["duplicates_dropped"] == 0
    assert stats["thin_sample_le10g"] == 81
    assert abs(priors["kelly olynyk"]["per_game"]["Points"] - 133 / 42) < 1e-3
    assert priors["marcus smart"]["games"] == 62


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
