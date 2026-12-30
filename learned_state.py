"""What the scheduled jobs learned, saved so the app can read it instead of relearning.

A learning run reads every graded line and refits a few dozen settings. In the app that took about
three minutes after a restart and held tens of thousands of rows in memory; it is why the server ran
out of memory on Dec 29 2026. The jobs do the same run anyway, on a longer history, every time they
price a board. So a job saves the result (core._save_learned) and the app loads it (core._restore_learned).

Only state saved by the same code is loaded: code_version() is a hash of the files that learn or use
these values, so after an update the app learns for itself until the next job has saved. Anything
missing, unknown or unreadable means "don't use it": restore changes nothing unless it can set every value.

Plain JSON, no pickle: a saved value can't run code.
"""
import base64
import hashlib
import importlib
import json
import os
import zlib

KEY, META = "learned_state_v1", "learned_state_meta_v1"
MAX_AGE_S = 24 * 3600          # older than this and the jobs have stopped: the app learns for itself
FILES = ("core.py", "learn.py", "model.py", "pricing.py", "gates.py", "sim_cal.py", "game_cal.py",
         "learned_state.py", os.path.join("bsim", "engine.py"))
# Every value a learning run sets outside learn.py. learn.py's own are found by name (see names()).
# tests/test_learned_state.py runs a real learn and fails if it changes anything not listed here.
EXTRA = {
    "core": ("LEARNED_WEIGHT", "BLEND_W", "CORR_SCALE", "MOMENTUM", "MARKET_CLV", "EV_BUMP", "PLAY_BUMP",
             "LEARN_REPORT", "CLOSE_SOURCES", "FLAGGED_RECORD"),
    "model": ("CHECK_W", "CHECK_W_SPORT", "CHECK_W_MKT", "SKEW_ON", "SKEW_LEARNED", "TRIAL_ON", "TRIAL_ON_MKT",
              "STACK_OFF", "STACK_OFF_BY_SPORT"),
    "bsim.engine": ("BLEND",),
}
SKIP = {"learn": ("STORES",)}  # only points at other values that are saved themselves
_PLAIN = (str, int, float, bool, type(None))


def code_version(root=None):
    """Short hash of the files that make or read learned values."""
    root = root or os.path.dirname(os.path.abspath(__file__))
    h = hashlib.sha256()
    for name in FILES:
        try:
            with open(os.path.join(root, name), "rb") as fh:
                h.update(name.encode() + b"\0" + fh.read() + b"\0")
        except OSError:
            h.update(name.encode() + b"\0missing\0")
    return h.hexdigest()[:16]


def enc(v):
    """A JSON-safe copy that dec() turns back into the same value: tuples, sets and
    dictionaries with keys that aren't text all survive. Raises TypeError on anything else."""
    if isinstance(v, _PLAIN):
        if type(v) in _PLAIN:
            return v
        return v.item() if hasattr(v, "item") else float(v) if isinstance(v, float) else int(v)
    if isinstance(v, dict):
        if all(type(k) is str and not k.startswith("__") for k in v):
            return {k: enc(x) for k, x in v.items()}
        return {"__d": [[enc(k), enc(x)] for k, x in v.items()]}
    if isinstance(v, list):
        return [enc(x) for x in v]
    if isinstance(v, tuple):
        return {"__t": [enc(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        items = [enc(x) for x in v]
        try:
            items.sort(key=lambda x: json.dumps(x, sort_keys=True))
        except TypeError:
            pass
        return {"__f" if isinstance(v, frozenset) else "__s": items}
    if callable(v) and hasattr(v, "steps"):                # a fitted curve (learn.isotonic_from)
        return {"__iso": [list(v.steps[0]), list(v.steps[1])]}
    if hasattr(v, "item") and not hasattr(v, "__len__"):   # a numpy number
        return enc(v.item())
    raise TypeError(f"can't save a {type(v).__name__}")


def _key(v):
    return tuple(_key(x) for x in v) if isinstance(v, list) else v


def dec(v):
    if isinstance(v, list):
        return [dec(x) for x in v]
    if isinstance(v, dict):
        if len(v) == 1:
            (tag, body), = v.items()
            if tag == "__d":
                return {dec(k): dec(x) for k, x in body}
            if tag == "__t":
                return tuple(dec(x) for x in body)
            if tag == "__s":
                return {dec(x) for x in body}
            if tag == "__f":
                return frozenset(dec(x) for x in body)
            if tag == "__iso":
                return importlib.import_module("learn").isotonic_from(*body)
        return {k: dec(x) for k, x in v.items()}
    return v


def names():
    """[(module name, value name)] of everything saved."""
    learn = importlib.import_module("learn")
    out = [("learn", n) for n in sorted(vars(learn))
           if n.isupper() and not n.startswith("_") and n not in SKIP["learn"]
           and isinstance(getattr(learn, n), (dict, set, list))]
    return out + [(m, n) for m, ns in EXTRA.items() for n in ns]


def capture():
    """{"module:NAME": value} for every learned value, encoded. Raises if one can't be saved,
    so half a state is never written."""
    return {f"{m}:{n}": enc(getattr(importlib.import_module(m), n)) for m, n in names()}


def pack(state, meta):
    raw = json.dumps({"meta": meta, "state": state}, separators=(",", ":")).encode()
    return base64.b64encode(zlib.compress(raw, 6)).decode()


def unpack(blob):
    """(meta, state) or None for anything that isn't a packed state."""
    try:
        doc = json.loads(zlib.decompress(base64.b64decode(blob)))
        meta, state = doc["meta"], doc["state"]
    except Exception:
        return None
    return (meta, state) if isinstance(meta, dict) and isinstance(state, dict) else None


def restore(state):
    """Put a captured state back. True when every value was set; False, with nothing changed,
    when the state doesn't hold exactly the values this code expects."""
    want = {f"{m}:{n}": (m, n) for m, n in names()}
    if not isinstance(state, dict) or set(state) != set(want):
        return False
    todo = []
    for key, (m, n) in want.items():
        mod = importlib.import_module(m)
        new = dec(state[key])
        old = getattr(mod, n)
        if type(new) is not type(old) and not (isinstance(old, dict) and isinstance(new, dict)):
            return False
        todo.append((mod, n, old, new))
    for mod, n, old, new in todo:
        # In place: other files hold these same objects (learn.STORES, `from model import ...`).
        if isinstance(old, (dict, set)):
            old.clear()
            old.update(new)
        elif isinstance(old, list):
            old[:] = new
        else:
            setattr(mod, n, new)
    return True
