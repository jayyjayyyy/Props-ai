"""sb() takes a json= parameter, which shadows the json module inside it.
A GET passes json=None, so parsing the reply with json.loads failed with
"'NoneType' object has no attribute 'loads'" on every read (Dec 17)."""
import importlib.util
import os

# A private copy of core: several test files swap core.sb for stubs and
# some leave it replaced (test_bundle does it at import time), so the
# shared module's sb may not be the real one by the time these run.
_spec = importlib.util.spec_from_file_location(
    "core_sb_shadow_copy",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core.py"))
core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(core)
_SB = core.sb


class _Resp:
    status_code = 200
    text = '[{"event_id": "a", "rows": [1, 2]}]'
    content = text.encode()

    def json(self):
        raise AssertionError("should parse text")


def test_sb_get_parses_reply_with_json_param_none():
    orig = core.requests.request
    core.requests.request = lambda *a, **k: _Resp()
    try:
        out = _SB("GET", "props_board", params={"select": "event_id"})
    finally:
        core.requests.request = orig
    assert out == [{"event_id": "a", "rows": [1, 2]}]


def test_sb_post_with_json_body_still_parses_reply():
    orig = core.requests.request
    seen = {}

    def fake(*a, **k):
        seen.update(k)
        return _Resp()
    core.requests.request = fake
    try:
        out = _SB("POST", "props_board", json={"x": 1})
    finally:
        core.requests.request = orig
    assert seen["json"] == {"x": 1}
    assert out[0]["event_id"] == "a"
