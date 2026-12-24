"""Look & feel + last-board resilience helpers (pure, no Streamlit).

- Theme / text size: Justin picks in Settings; stored in ui_prefs JSON.
  Themes stay in the dark family the cards were designed for (a true
  light theme needs the card surfaces reworked, not just variables):
  "night" is today's look, "oled" is true-black for phone screens,
  "contrast" brightens text/borders for glare.
- Skeleton placeholders while a pull runs, so a tap shows progress
  shaped like the result instead of a blank gap.
- BoardFallback: keep the last boards that loaded per sport; when the
  saved-boards read fails, serve those (labeled) instead of pretending
  nothing was ever pulled.
- merge_changed: settings saves write only the keys this session
  actually changed, merged over a fresh read, so two open sessions
  (phone + desktop) stop overwriting each other's prefs/favorites.
"""
import html
import json

THEMES = {
    "night": "🌙 Night (default)",
    "oled": "⬛ True black (OLED)",
    "contrast": "🔆 High contrast (glare)",
}
TEXT_SIZES = {
    "standard": "Standard",
    "large": "Large",
    "xlarge": "Extra large",
}

_THEME_CSS = {
    "night": "",
    "oled": """
  :root {--night: #000000; --rink: #05080D; --rink2: #0A1018;
         --line: rgba(176,186,255,.24); --deep: #000000;
         --g-page: linear-gradient(#000000, #000000);
         --g-card: linear-gradient(180deg, #0B1420, #05080D);
         --g-hero: linear-gradient(180deg, #0A2B36, #05141B);}
  [data-testid="stAppViewContainer"] {background: #000000;}
  [data-testid="stSidebar"] {background: #000000;}
""",
    "contrast": """
  :root {--night: #0A1220; --rink: #16263C; --rink2: #1F3350;
         --line: rgba(200,208,255,.5); --deep: #050816;
         --g-card: linear-gradient(180deg, #1F3350, #16263C); --g-edge: #6E8FBC; --chalk: #FFFFFF;
         --fog: #C7D5E4; --hit: #4DFFB0; --miss: #FF7A88;
         --heat: #FFD166; --gold: #FFD166;}
  [data-testid="stAppViewContainer"] {background: var(--night);}
""",
}

_TEXT_CSS = {
    "standard": "",
    "large": """
  html {font-size: 17.5px;}
  .block-container {max-width: 820px;}
""",
    "xlarge": """
  html {font-size: 19.5px;}
  .block-container {max-width: 880px;}
  .stButton button, [data-testid="stPopover"] button {min-height: 52px;}
""",
}

_SKELETON_CSS = """
  .skel {border: 1px solid var(--line); border-radius: 14px;
         padding: 16px; margin: 8px 0;}
  .skel .skel-lab {color: var(--fog); font-size: .92rem; margin-bottom: 10px;}
  .skel .skel-bar {height: 14px; border-radius: 7px; margin: 8px 0;
         background: linear-gradient(90deg, rgba(255,255,255,.05),
                     rgba(255,255,255,.16), rgba(255,255,255,.05));
         background-size: 200% 100%; animation: skel-pulse 1.2s infinite;}
  .skel .skel-bar.w60 {width: 60%;} .skel .skel-bar.w80 {width: 80%;}
  @keyframes skel-pulse {0% {background-position: 200% 0;}
                         100% {background-position: -200% 0;}}
  @media (prefers-reduced-motion: reduce) {
    .skel .skel-bar {animation: none;}}
"""


def parse_appearance(prefs):
    """(theme, text_size) from a ui_prefs dict / JSON string / garbage."""
    if isinstance(prefs, str):
        try:
            prefs = json.loads(prefs)
        except ValueError:
            prefs = {}
    if not isinstance(prefs, dict):
        prefs = {}
    # isinstance first: an unhashable corrupted value (list/dict)
    # crashed the `in` check and with it every page load.
    theme = prefs.get("theme")
    theme = theme if isinstance(theme, str) and theme in THEMES else "night"
    size = prefs.get("text_size")
    size = size if isinstance(size, str) and size in TEXT_SIZES \
        else "standard"
    return theme, size


def appearance_css(theme, text_size):
    """Override CSS injected after the main stylesheet. Always carries
    the skeleton styles; theme/text overrides only when non-default."""
    theme = theme if isinstance(theme, str) and theme in THEMES else "night"
    text_size = text_size if isinstance(text_size, str) \
        and text_size in TEXT_SIZES else "standard"
    return _SKELETON_CSS + _THEME_CSS[theme] + _TEXT_CSS[text_size]


def skeleton_html(label):
    """Pulsing placeholder shaped like a card, shown while a pull runs."""
    return (f'<div class="skel"><div class="skel-lab">'
            f'{html.escape(str(label or "")[:80])}</div>'
            '<div class="skel-bar w60"></div>'
            '<div class="skel-bar"></div>'
            '<div class="skel-bar w80"></div></div>')


class BoardFallback:
    """Last boards that loaded, per sport, for when the read fails.

    get(sport, load_fn) -> (boards, offline). load_fn() returns the
    boards dict or raises. A successful load (even an empty one --
    no games pulled yet is a real answer) replaces the fallback and
    clears the offline flag. A failed load serves the last good
    boards with offline=True so the UI can label them instead of
    claiming nothing was pulled.
    """

    def __init__(self):
        self._good = {}
        self._offline = {}

    def get(self, sport, load_fn):
        sport = str(sport)
        try:
            boards = load_fn() or {}
        except Exception:
            self._offline[sport] = True
            return self._good.get(sport, {}), True
        self._good.pop(sport, None)
        self._good[sport] = boards
        self._offline[sport] = False
        # Fallback boards duplicate the session memo's boards; keep the
        # the most recent scope only (memory cap, Dec 16 OOM).
        while len(self._good) > 1:
            self._good.pop(next(iter(self._good)))
        return boards, False

    def offline(self, sport):
        return bool(self._offline.get(str(sport)))

    def last_good(self, sport):
        return self._good.get(str(sport), {})


def merge_changed(fresh, session, changed):
    """Settings write that can't clobber another session.

    fresh: dict just read from the DB (may hold newer values from
    another device). session: this session's copy. changed: keys this
    session is setting now. Only keys whose value actually differs
    from the session copy are written, merged over fresh -- so a
    rerun that re-saves every pref (the main flow does) writes
    nothing, and a phone tap can't undo a desktop change to a
    different key. Returns (merged_to_save, new_session, did_change).
    """
    fresh = fresh if isinstance(fresh, dict) else {}
    session = session if isinstance(session, dict) else {}
    if not isinstance(changed, dict):
        changed = {}
    diff = {k: v for k, v in changed.items()
            if session.get(k) != v}
    if not diff:
        return None, session, False
    return {**fresh, **diff}, {**session, **diff}, True
