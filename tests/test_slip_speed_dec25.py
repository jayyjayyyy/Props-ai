"""Dec 25 2026: reading an uploaded bet faster.

Big photos are shrunk before they go to Gemini, thinking is set to its lowest level, the model
that worked is tried first next time, a finished read is kept, and legs are matched at once."""
import io
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import core  # noqa: E402
import slip  # noqa: E402


def _png(w, h, mode="RGB"):
    from PIL import Image, ImageDraw
    im = Image.new(mode, (w, h), (255, 255, 255, 0) if mode == "RGBA" else "white")
    d = ImageDraw.Draw(im)
    for y in range(0, h, 40):
        d.text((20, y), "LeBron James Over 25.5 Points -110", fill="black")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def test_big_screenshot_is_shrunk_to_a_jpeg():
    from PIL import Image
    raw = _png(1290, 2796)
    data, mime = slip.shrink(raw, "image/png")
    im = Image.open(io.BytesIO(data))
    assert mime == "image/jpeg" and max(im.size) == slip.MAX_SIDE and len(data) < len(raw)
    assert abs(im.size[0] / im.size[1] - 1290 / 2796) < 0.01          # shape kept


def test_small_or_unreadable_images_pass_through():
    small = _png(600, 900)
    assert slip.shrink(small, "image/png") == (small, "image/png")
    assert slip.shrink(b"not an image", "image/png") == (b"not an image", "image/png")
    assert slip.shrink(None) == (None, "image/png")


def test_transparent_png_gets_a_white_background():
    from PIL import Image
    data, mime = slip.shrink(_png(2400, 2400, "RGBA"), "image/png")
    im = Image.open(io.BytesIO(data))
    assert mime == "image/jpeg" and im.mode == "RGB" and im.getpixel((5, 5))[0] > 240


def test_thinking_options_by_model():
    two = slip._think_options("gemini-2.5-flash")
    assert two[0].thinking_budget == 0 and two[-1] is None
    three = slip._think_options("gemini-3.5-flash")
    assert three[0].thinking_level.value.lower() == "minimal" and three[-1] is None
    assert all(o is None or o.thinking_budget is None for o in three)   # 3.x rejects a budget
    alias = slip._think_options("gemini-flash-latest")
    assert alias[-1] is None and any(o is not None and o.thinking_budget == 0 for o in alias)


class _Resp:
    def __init__(self, text):
        self.text = text


class _FakeModels:
    def __init__(self, log, refuse_minimal=(), dead=()):
        self.log, self.refuse, self.dead = log, set(refuse_minimal), set(dead)

    def generate_content(self, model, contents, config):
        tc = config.thinking_config
        self.log.append((model, None if tc is None else (tc.thinking_level and tc.thinking_level.value, tc.thinking_budget)))
        if model in self.dead:
            raise RuntimeError("404 NOT_FOUND model retired")
        if model in self.refuse and tc is not None:
            raise RuntimeError("400 INVALID_ARGUMENT: thinking level not supported")
        return _Resp('{"legs": [{"sport": "NBA", "player": "LeBron James", "market": "Points", '
                     '"side": "Over", "line": 25.5, "odds": -110}], "parlay_odds": null}')


def _with_fake(models, fake, fn):
    from google import genai
    old_client, old_models, old_key = genai.Client, core.gemini_models, core.GEMINI_KEY

    class C:
        def __init__(self, api_key=None):
            self.models = fake
    genai.Client, core.gemini_models, core.GEMINI_KEY = C, (lambda client: list(models)), "k"
    slip._WORKED.update(model=None, think={})
    slip._READS.clear()
    try:
        return fn()
    finally:
        genai.Client, core.gemini_models, core.GEMINI_KEY = old_client, old_models, old_key
        slip._WORKED.update(model=None, think={})
        slip._READS.clear()


def test_reads_with_low_thinking_and_remembers_what_worked():
    log = []
    fake = _FakeModels(log, refuse_minimal={"gemini-3.5-flash"}, dead={"gemini-4-flash"})

    def run():
        out = slip.ai_parse(None, _png(800, 1200))
        assert out["legs"][0]["player"] == "LeBron James"
        first = list(log)
        # retired 4-flash once, then 3.5 refuses minimal and low, then reads on its default
        assert first[0][0] == "gemini-4-flash" and first[-1] == ("gemini-3.5-flash", None)
        log.clear()
        slip.ai_parse("Celtics -3.5 -110")          # new bet: straight to what worked
        assert log == [("gemini-3.5-flash", None)]
        log.clear()
        slip.ai_parse("Celtics -3.5 -110")          # same bet again: no call at all
        assert log == []
    _with_fake(["gemini-4-flash", "gemini-3.5-flash"], fake, run)


def test_minimal_thinking_used_when_the_model_takes_it():
    log = []

    def run():
        slip.ai_parse("Jokic over 10.5 rebounds")
        assert log == [("gemini-3.5-flash", ("MINIMAL", None))]
    _with_fake(["gemini-3.5-flash"], _FakeModels(log), run)


def test_upload_reaches_gemini_shrunk():
    seen = {}

    class M(_FakeModels):
        def generate_content(self, model, contents, config):
            seen["bytes"] = len(contents[0].inline_data.data)
            seen["mime"] = contents[0].inline_data.mime_type
            return super().generate_content(model, contents, config)
    raw = _png(1290, 2796)
    _with_fake(["gemini-2.5-flash"], M([]), lambda: slip.ai_parse(None, raw, "image/png"))
    assert seen["mime"] == "image/jpeg" and seen["bytes"] < len(raw)


def test_legs_are_matched_at_once_and_stay_in_order():
    # Just the helper, cut from app.py: importing the whole app reloads modules (freshen) and
    # upsets tests that run after this one.
    import types
    from concurrent.futures import ThreadPoolExecutor
    with open(os.path.join(os.path.dirname(__file__), "..", "app.py"), encoding="utf-8") as fh:
        src = fh.read()
    app = types.ModuleType("read_legs_only")
    app.ThreadPoolExecutor = ThreadPoolExecutor
    piece = src[src.index("def read_legs(legs, sports_for):"):src.index("def read_leg(leg, sports):")]
    exec(compile(piece, "app.py:read_legs", "exec"), app.__dict__)
    old = None
    active, peak, lock = [0], [0], threading.Lock()

    def slow(leg, sports):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.2)
        with lock:
            active[0] -= 1
        if leg["n"] == 2:
            raise ValueError("no game")
        return {"n": leg["n"], "sports": sports}
    app.read_leg = slow
    try:
        legs = [{"n": i, "sport": "NBA"} for i in range(6)]
        t0 = time.time()
        out = app.read_legs(legs, lambda lg: [lg["sport"]])
        took = time.time() - t0
    finally:
        app.__dict__.pop('read_leg', None)
    assert [r["n"] if r else None for r, _ in out] == [0, 1, None, 3, 4, 5]
    assert isinstance(out[2][1], ValueError) and out[0][1] is None
    assert peak[0] > 1 and took < 0.2 * 6 * 0.6               # ran together, not one by one
    assert app.read_legs([], lambda lg: []) == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
