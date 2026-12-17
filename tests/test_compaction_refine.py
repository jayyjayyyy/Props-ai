"""Compaction pass: dead code removed, shared synonym table, freshen coverage.

Pins behavior that must not change: slip market normalization still maps
every word it used to (plus quick-add's extra synonyms), stored-score
parsing keeps its rule, and lazy modules (model/share) are freshen-checked
so a deploy can't leave them stale in memory.
"""
import os

import feeds
import quickadd
import slip

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(name):
    with open(os.path.join(ROOT, name)) as fh:
        return fh.read()


def test_slip_shares_quickadd_synonyms():
    assert slip.SYN is quickadd.MARKET_SYN
    # every mapping slip had before the merge still resolves the same
    for word, market in [("pts", "Points"), ("boards", "Rebounds"),
                         ("sog", "Shots on Goal"), ("pass yds", "Pass Yds"),
                         ("team total", "Team Total"),
                         ("total", "Game Total"), ("k", "Strikeouts")]:
        assert slip.norm_market(word) == market, word
    assert slip.norm_market("garbage") is None


def test_stored_score_rule_unchanged():
    assert feeds._stored_score("12") == 12
    assert feeds._stored_score(-1) is None
    assert feeds._stored_score("nan") is None
    assert feeds._stored_score(None) is None


def test_dead_code_stays_dead():
    app = _src("app.py")
    assert "def top_plays_html" not in app
    assert ".tps" not in app and ".tp-" not in app
    assert "def watch_button" not in app
    for name, dead in [("core.py", "def _hit_chance"),
                       ("learn.py", "def _share_weights"),
                       ("sim_dist.py", "def continuous_moments"),
                       ("bsim/dfs.py", "def parse_kalshi"),
                       ("backfill_5wk.py", "def load_player_logs")]:
        assert dead not in _src(name), (name, dead)


def test_lazy_modules_freshen_checked():
    app = _src("app.py")
    line = next(ln for ln in app.splitlines()
                if ln.startswith('freshen.freshen(("teams"'))
    # model/share are lazy-imported; freshen only reloads loaded modules,
    # so listing them costs nothing at startup and prevents stale deploys.
    assert '"model"' in line and '"share"' in line
    # quickadd must freshen before slip binds its synonym table
    assert line.index('"quickadd"') < line.index('"slip"')


def test_big_settings_exclude_pull_only_blobs():
    import core
    for key in ("shadow_trainer_v1", "alert_ledger",
                "history_warehouse_v1", "auto_backfill_5wk_v1"):
        assert key in core.BIG_SETTING_KEYS, key


def test_moneypuck_line_index_matches_scan():
    import moneypuck
    # multi-word surnames used to silently miss; index fixes the join
    row = moneypuck.best_line_for("Joel Eriksson Ek")
    assert row and "Eriksson Ek" in row["name"]
    assert moneypuck.best_line_for("Nobody Here") is None
    assert moneypuck.best_line_for("") is None


def test_nfl_team_stats_cached():
    import nfl_team_stats
    assert nfl_team_stats.teams() is nfl_team_stats.teams()
    assert nfl_team_stats.lookup("KC")


def test_orphan_css_gone():
    app = _src("app.py")
    for sel in (".meter", ".mcb", ".bars", ".ten-t", ".sb .num"):
        assert sel not in app, sel
