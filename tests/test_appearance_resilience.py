"""Appearance (theme/text size), skeleton, last-board resilience,
settings merge races, slip clean robustness.

Run: python tests/test_appearance_resilience.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import appearance as ap  # noqa: E402

# --- parse: defaults on garbage, valid values kept ---
assert ap.parse_appearance(None) == ("night", "standard")
assert ap.parse_appearance("not json") == ("night", "standard")
assert ap.parse_appearance({"theme": "oled", "text_size": "large"}) == \
    ("oled", "large")
assert ap.parse_appearance({"theme": "neon", "text_size": "huge"}) == \
    ("night", "standard")
assert ap.parse_appearance('{"theme": "contrast"}') == \
    ("contrast", "standard")

# --- css: skeleton always; overrides only when non-default ---
css = ap.appearance_css("night", "standard")
assert ".skel" in css and "font-size: 17.5px" not in css
assert "#000000" in ap.appearance_css("oled", "standard")
assert "--fog: #C7D5E4" in ap.appearance_css("contrast", "standard")
assert "font-size: 19.5px" in ap.appearance_css("night", "xlarge")
assert ap.appearance_css("bogus", "bogus") == css

# --- skeleton escapes its label ---
h = ap.skeleton_html("<script>x</script>")
assert "<script>" not in h and "skel-bar" in h

# --- BoardFallback: failure serves last good, labeled offline ---
fb = ap.BoardFallback()
boards, off = fb.get("NBA", lambda: {"g1": {"id": "g1"}})
assert boards and not off and not fb.offline("NBA")


def boom():
    raise RuntimeError("db down")


boards, off = fb.get("NBA", boom)
assert boards == {"g1": {"id": "g1"}} and off and fb.offline("NBA")
# No last good for another sport: empty + offline, not a crash.
boards, off = fb.get("NHL", boom)
assert boards == {} and off
# A successful empty load is a real answer: replaces fallback,
# clears offline (no games pulled yet != database down).
boards, off = fb.get("NBA", lambda: {})
assert boards == {} and not off and fb.last_good("NBA") == {}

# --- merge_changed: no clobbering another session ---
# Main flow re-saves every pref each tap: nothing changed -> no write.
merged, session, changed = ap.merge_changed(
    {"sport": "NHL", "theme": "oled"}, {"sport": "NBA"},
    {"sport": "NBA"})
assert not changed and merged is None and session == {"sport": "NBA"}
# This session changed sport; desktop changed theme meanwhile.
# Merged write keeps desktop's theme.
merged, session, changed = ap.merge_changed(
    {"sport": "NBA", "theme": "oled"}, {"sport": "NBA", "theme": "night"},
    {"sport": "NHL", "theme": "night"})
assert changed and merged == {"sport": "NHL", "theme": "oled"}, merged
assert session == {"sport": "NHL", "theme": "night"}
assert ap.merge_changed(None, None, {"a": 1})[0] == {"a": 1}

# --- slip.clean survives Gemini shape surprises ---
import slip  # noqa: E402

out = slip.clean({"legs": ["junk", None, {"market": "Points",
                                           "side": 7, "line": "x",
                                           "player": "Tatum"}],
                  "parlay_odds": "+650"})
assert len(out["legs"]) == 1 and out["legs"][0]["side"] == ""
assert out["legs"][0]["line"] is None and out["parlay_odds"] == 650
assert slip.clean(None) == {"legs": [], "parlay_odds": None}
assert slip.clean({"legs": "nope"})["legs"] == []

# --- app wiring ---
app = open(os.path.join(ROOT, "app.py")).read()
assert "appearance.parse_appearance" in app
assert "🎨 Appearance" in app
assert "BoardFallback" in app and "boards_offline" in app
assert "last saved board" in app
assert "skeleton(" in app
assert "stale_inputs" in app
assert "12 * 1024 * 1024" in app
assert "merge_changed" in app and "setting_fresh" in app
core = open(os.path.join(ROOT, "core.py")).read()
assert "save_setting_if_absent" in core
assert "ignore-duplicates" in core
auth = open(os.path.join(ROOT, "ui_auth.py")).read()
assert "save_setting_if_absent" in auth

print("test_appearance_resilience: all passed")
