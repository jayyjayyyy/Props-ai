"""Honest adoption (event-blocked gates) + phone diet + schema chunks + CI doc.

Offline, script-style like the other tests. The adoption tests pin the
leakage fixes: no game straddles a train/holdout cut, alt-line duplicates
do not inflate n_eff past a threshold, and a candidate that only wins
in-sample (or by less than the margin) is not adopted.
"""
import glob
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import core  # noqa: E402
import learn  # noqa: E402
import validation  # noqa: E402


# ---------- A: event-blocked splits ----------
def test_blocked_split_never_straddles_a_game():
    groups = [f"g{i // 10}" for i in range(200)]          # 20 games x 10 rows
    tr, ho = learn.blocked_split(groups)
    assert not ({groups[i] for i in tr} & {groups[i] for i in ho})
    assert 120 <= len(tr) <= 160 and ho                    # near the 70% target
    # One huge game straddling the target moves whole to one side.
    groups = ["a"] * 60 + ["big"] * 60 + ["b"] * 60
    tr, ho = learn.blocked_split(groups)
    assert not ({groups[i] for i in tr} & {groups[i] for i in ho})
    # Unknown groups split freely (old row-wise behaviour).
    tr, ho = learn.blocked_split([None] * 100)
    assert len(tr) == 70 and len(ho) == 30


def test_pick_blend_grouped_adoption_and_n_eff_gate():
    rnd = random.Random(11)
    pairs, groups, rows = [], [], []
    for g in range(960):
        true = rnd.uniform(0.3, 0.7)
        hit = 1.0 if rnd.random() < true else 0.0
        for alt in range(4):                               # alt lines, one outcome
            pairs.append((min(0.95, max(0.05, true + rnd.gauss(0, 0.10))),
                          true, hit))                      # model sharper
            groups.append(f"g{g}")
            rows.append({"event_id": f"g{g}", "market": "Points",
                         "selection": "Al", "side": "Over"})
    gw = learn.group_weights(rows)
    w, info = learn.pick_blend(pairs, prior=1.0, min_n=80, weights=gw, groups=groups)
    assert info["split"] == "event-blocked" and w is not None and w < 0.7, info
    # Same rows, threshold above the n_eff (~960 games, not 3,840 rows): refuse.
    w2, info2 = learn.pick_blend(pairs, prior=1.0, min_n=1200, weights=gw, groups=groups)
    assert w2 is None and "need" in info2["reason"], info2
    # Close variant reports the blocked split too.
    quads = [(m, s, h, s) for m, s, h in pairs]
    w3, info3 = learn.pick_blend_close(quads, prior=1.0, min_n=60,
                                       weights=gw, groups=groups)
    assert info3["split"] == "event-blocked" and w3 is not None, info3


def test_book_weights_alt_lines_do_not_manufacture_a_sample():
    rnd = random.Random(4)
    rows = []
    for g in range(60):                                    # only 60 games...
        true = rnd.uniform(0.3, 0.7)
        y = "win" if rnd.random() < true else "loss"
        noisy = lambda s: min(0.97, max(0.03, true + rnd.gauss(0, s)))  # noqa: E731
        bp = {"sharp": noisy(0.01), "a": noisy(0.12), "b": noisy(0.12), "c": noisy(0.12)}
        for alt in range(20):                              # ...x20 alt lines each
            rows.append({"event_id": f"g{g}", "market": "Points", "selection": "Al",
                         "side": "Over", "result": y, "book_probs": bp})
    w, info = learn.book_weights(rows)
    assert w == {} and not info["adopted"], info           # n_eff is ~60, not 1200
    assert info["n"] <= 61 and info["split"] == "event-blocked", info


def test_corr_and_momentum_grouped_weights_use_game_units():
    # Momentum: 100 games x 10 lines each (train slice is ~70 games), real carry. Game-unit fit adopts;
    # the same samples counted as 800 independent lines would too, but a
    # 30-game version must refuse even though it has 300 lines.
    rnd = random.Random(9)
    def samples(n_games):
        out, groups, weights = [], [], []
        for g in range(n_games):
            for _ in range(10):
                early = rnd.gauss(0, 0.03)
                out.append((early, 0.35 * early + rnd.gauss(0, 0.01)))
                groups.append(f"g{g}")
                weights.append(0.1)
        return out, groups, weights
    s, g, w = samples(100)
    lam, info = learn.fit_momentum(s, min_n=60, weights=w, groups=g, shrink_k=60)
    assert lam is not None and info["split"] == "event-blocked", info
    s, g, w = samples(30)
    lam, info = learn.fit_momentum(s, min_n=60, weights=w, groups=g, shrink_k=60)
    assert lam is None and "need" in info["reason"], info

    # Corr: pairs carry event groups + one-game-counts-once weights.
    import numpy as np
    from statistics import NormalDist
    rng = np.random.default_rng(5)
    pairs, groups, weights = [], [], []
    for game in range(220):
        for _ in range(8):
            p1, p2 = rng.uniform(0.3, 0.7, 2)
            z = rng.multivariate_normal([0, 0], [[1, 0.375], [0.375, 1]])
            y = float(z[0] < NormalDist().inv_cdf(p1)
                      and z[1] < NormalDist().inv_cdf(p2))
            pairs.append((p1, p2, 0.75, y))
            groups.append(f"g{game}")
            weights.append(1 / 8)
    scale, info = learn.fit_corr_scale(pairs, min_n=100, weights=weights, groups=groups)
    assert info["split"] == "event-blocked" and info["n"] == 220, info
    assert scale is not None and 0.25 <= scale <= 0.75, info


def test_skew_and_trials_need_the_holdout_margin_not_just_all_picks():
    rnd = random.Random(3)
    rows = []
    # Older 70%: skew is much sharper. Newest 30%: identical curves, so the
    # all-picks score still favours skew but the holdout margin is zero.
    for i in range(400):
        true = rnd.uniform(0.3, 0.7)
        y = "win" if rnd.random() < true else "loss"
        noisy = min(0.95, max(0.05, true + rnd.gauss(0, 0.12)))
        skew = true if i < 280 else noisy
        rows.append({"event_id": f"g{i}", "market": "Rec Yds", "result": y,
                     "model_checks": {"proj": noisy, "skew_trial": skew}})
    on, rep = learn.fit_skew(rows, {"Rec Yds"})
    assert on == set() and rep["Rec Yds"]["adopted"] is False, rep
    assert rep["Rec Yds"]["split"] == "event-blocked"
    # Trial check that only helps on older picks likewise stays off.
    trows = []
    for i in range(1500):
        true = rnd.uniform(0.15, 0.85)
        y = "win" if rnd.random() < true else "loss"
        base = min(0.95, max(0.05, true + rnd.gauss(0, 0.08)))
        trial = true if i < 1050 else base
        trows.append({"event_id": f"g{i}", "result": y, "model_prob": base,
                      "model_checks": {"permin_trial": trial}})
    on, rep = learn.fit_trials(trows, ("permin",), 0.12)
    assert on == set(), rep


def test_walk_forward_split_is_event_blocked():
    rows = []
    for g in range(120):
        win = g % 2 == 0
        for _alt in range(5):
            rows.append({"event_id": f"g{g}", "market": "Points", "selection": "Al",
                         "side": "Over", "result": "win" if win else "loss",
                         "model_checks": {"proj": 0.8 if win else 0.2, "l5": 0.5,
                                          "sim": 0.8 if win else 0.2}})
    _w, report = learn.walk_forward(rows, {"proj": 0.3, "l5": 0.2}, min_train=40)
    assert report["split"] == "event-blocked", report
    assert report["n"] <= 121, report                      # 120 games, not 600 rows


def test_paged_cap_is_logged_not_silent():
    rows = [{"i": i} for i in range(5000)]
    def fake_sb(method, table, params=None, json=None, prefer=None):
        off = int((params or {}).get("offset", 0))
        return rows[off:off + 1000]
    logged = []
    saved_sb, saved_log = core.sb, core.log_fail
    core.sb = fake_sb
    core.log_fail = lambda where, exc, **kw: logged.append((where, str(exc)))
    try:
        got = core._paged("props_picks", {"select": "*"}, cap=2000)
        assert len(got) == 2000
        assert any("cap" in where and "2000" in msg for where, msg in logged), logged
        logged.clear()
        got = core._paged("props_picks", {"select": "*"}, cap=50000)
        assert len(got) == 5000 and not logged             # under cap: quiet
    finally:
        core.sb, core.log_fail = saved_sb, saved_log


def test_validation_frozen_slice_snaps_to_event_boundary():
    rows = []
    for g in range(40):                                    # 40 games x 10 rows
        for _ in range(10):
            rows.append({"sport": "NBA", "market": "Points", "side": "Over",
                         "p_cal": 0.6, "model_prob": 0.6, "market_prob": 0.6,
                         "result": "win" if g % 2 else "loss",
                         "event_id": f"g{g}",
                         "commence_time": f"2026-01-{g + 1:02d}T18:00:00Z"
                         if g < 28 else f"2026-02-{g - 27:02d}T18:00:00Z",
                         "pick_key": f"k{len(rows)}"})
    rep = validation.walk_forward(rows)
    assert rep["frozen_split"] == "event-blocked"
    assert rep["frozen_n"] % 10 == 0 and rep["frozen_n"] > 0, rep["frozen_n"]
    assert rep["frozen_events"] == rep["frozen_n"] // 10


def test_core_grouped_sample_helpers():
    hist = {("e1", "Points", "Al", "Over", 20.5): [0.50, 0.53, 0.55],
            ("e1", "Points", "Bo", "Over", 9.5): [0.40, 0.42, 0.44],
            ("e2", "Points", "Cy", "Over", 9.5): [0.40, 0.42, 0.44]}
    samples, groups, weights = core.momentum_samples_grouped(hist, ["e1", "e2"])
    assert groups == ["e1", "e1", "e2"] and weights == [0.5, 0.5, 1.0]
    assert core.momentum_samples(hist, ["e1", "e2"]) == samples
    rows = [
        {"event_id": "g", "market": "Points", "selection": "Al", "side": "Over",
         "point": 20.5, "prob": 50, "result": "win"},
        {"event_id": "g", "market": "Rebounds", "selection": "Al", "side": "Over",
         "point": 6.5, "prob": 50, "result": "win"},
        {"event_id": "g", "market": "Assists", "selection": "Al", "side": "Over",
         "point": 4.5, "prob": 50, "result": "loss"},
    ]
    grouped = core.corr_pairs_grouped(rows)
    pairs, groups, weights = grouped["player_other"]
    assert len(pairs) == len(groups) == len(weights)
    assert abs(sum(weights) - 1.0) < 1e-9                  # one game counts once
    assert core.corr_pairs(rows)["player_other"] == pairs


# ---------- B: phone diet (source-level, verdict logic untouched) ----------
def _src(name):
    with open(os.path.join(ROOT, name)) as f:
        return f.read()


def test_phone_compact_css_wins_and_auto_is_compact():
    app = _src("app.py") + _src("app_style.py")  # base CSS lives in app_style.py
    media = app[app.rindex("@media (max-width: 640px)"):]
    assert ".tk.tk-compact .sb.rg, .tk.tk-compact .sb.rg .ring" in media
    assert "width: 72px !important; height: 72px !important" in media
    assert 'if _density in ("compact", "auto"):' in app
    assert "Auto (compact)" in app


def test_phone_first_card_consolidation():
    app = _src("app.py")
    # Digest is a status strip, not three metric columns.
    digest = app[app.index("def tonight_digest"):app.index("def tonight_tab")]
    assert "status-strip" in digest and ".metric(" not in digest
    # Tonight-10s: strip first, full grid folded; counts not duplicated.
    ten = app[app.index("def tonight_10s"):app.index("def read_strip")]
    assert "status-strip" in ten and "st.expander" in ten
    assert 'play_count"]} PLAY' not in ten
    # Your-book selectbox renders after the best-bets cards, collapsed.
    best = app[app.index("def best_tonight"):app.index("def record_strip")]
    assert best.index('show(visible_best, "gate", "b"') < best.index('key="your_book_pick"')
    assert "Your book" in best and "expanded=False" in best
    # Slate hero is one slim strip now.
    ui = _src("ui_panels.py")
    slate = ui[ui.index("def slate_html"):ui.index("def hero_html")]
    assert "status-strip" in slate and "hero-stats" not in slate


def test_card_actions_primary_plus_more_with_lazy_share():
    app = _src("app.py")
    show = app[app.index("def show(picks"):app.index("def links_html")]
    assert ".columns(3)" in show and "btnrow_" in show   # one keyed row of 3
    assert 'st.popover("More"' in show and "_watch_form" in show
    assert "lazy=True" in show and "copy_text" in show
    assert "watch_button(r" not in show                    # no nested popovers
    share = app[app.index("def share_button"):app.index("def show(picks")]
    assert "lazy" in share and "sh_want_" in share         # PNG only after tap


# ---------- C: schema chunks ----------
def test_schema_chunks_reproduce_schema_sql():
    schema = _src(os.path.join("supabase", "schema.sql")).splitlines()
    expected = [l for l in schema[17:] if l.strip()]       # past the header comment
    chunk_dir = os.path.join(ROOT, "docs", "schema-chunks")
    files = sorted(f for f in os.listdir(chunk_dir)
                   if re.match(r"(0[1-9]|1[0-2])-.*\.sql$", f))
    assert len(files) == 12, files
    got = []
    for i, name in enumerate(files, 1):
        text = open(os.path.join(chunk_dir, name)).read()
        assert f"chunk {i} of 12" in text, name
        assert "CLEAR the SQL editor" in text, name
        assert "stray extra ')'" in text, name
        lines = text.splitlines()
        body = lines[lines.index("") + 1:]                 # drop header comment
        got += [l for l in body if l.strip()]
    assert got == expected
    pre = open(os.path.join(chunk_dir, "00-preflight.sql")).read()
    queries = [l for l in pre.splitlines()
               if l.strip().lower().startswith("select ")]
    assert len(queries) == 5, queries
    assert "ZERO rows" in pre
    readme = open(os.path.join(chunk_dir, "README.md")).read()
    assert "00-preflight" in readme and "stray extra" in readme
    for name in files:
        assert name[:-4] in readme, name


# ---------- D: CI paste-in runs every test and compiles every module ----------
def _ci_block_ok(block, where):
    run_lines = [l.strip() for l in block.splitlines() if "- run:" in l]
    assert any(l.endswith("python tests/run_all.py") for l in run_lines), (where, run_lines)
    compile_lines = [l for l in run_lines if "py_compile" in l]
    assert len(compile_lines) == 1, where
    for part in ("jobs/*.py", "bsim/*.py", "tests/*.py"):
        assert part in compile_lines[0], (where, part)
    for mod in glob.glob(os.path.join(ROOT, "*.py")):
        assert os.path.basename(mod) in compile_lines[0], (where, mod)


def test_ci_paste_in_covers_all_tests_and_modules():
    doc = _src(os.path.join("docs", "CI_PASTE_IN.md"))
    assert "403" in doc
    block = doc[doc.index("with this consolidated block"):]
    block = block[block.index("```yaml"):block.index("```", block.index("```yaml") + 7)]
    _ci_block_ok(block, "docs/CI_PASTE_IN.md")
    # The runner finds every test file by itself.
    runner = _src(os.path.join("tests", "run_all.py"))
    assert 'glob.glob(os.path.join(HERE, "test_*.py"))' in runner
    wf = _src(os.path.join(".github", "workflows", "tests.yml"))
    if "run_all.py" in wf:
        # The workflow's py_compile list is hand-maintained and went
        # stale (missing ui_guard/history/shadow modules). Coverage is
        # guaranteed either by a complete list in the workflow or by
        # run_all.py compiling every module itself -- require one.
        try:
            _ci_block_ok(wf, "tests.yml")
        except AssertionError:
            assert "def compile_all" in runner, "tests.yml list stale and run_all does not compile all"
            for pat in ('"*.py"', '"jobs/*.py"', '"bsim/*.py"',
                        '"scripts/*.py"', '"tools/*.py"', '"tests/*.py"'):
                assert pat in runner, pat


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print("ok", name)
    print("honest adoption + phone tests passed")
