"""_paged: keyset paging on the graded-rows order returns exactly what offset paging did."""
import os
import random
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("PROPS_JOB", "1")

import core  # noqa: E402

ORDER = "commence_time.desc,pick_key.asc"


def _unq(v):
    assert v.startswith('"') and v.endswith('"'), v
    return v[1:-1].replace('\\"', '"').replace("\\\\", "\\")


def _fake_db(rows, log):
    """Minimal PostgREST: order commence_time desc (nulls first) then pick_key, limit/offset,
    and the one 'or' keyset filter _paged sends."""
    def key(r):
        ct = r["commence_time"]
        return (0 if ct is None else 1, "" if ct is None else "".join(chr(0x10FFFF - ord(c)) for c in ct),
                r["pick_key"])
    ordered = sorted(rows, key=key)

    def sb(method, table, params=None, json=None, prefer=None):
        log.append(dict(params))
        got = ordered
        if "or" in params:
            m = re.fullmatch(r'\(commence_time\.lt\.(".*?(?<!\\)"),and\(commence_time\.eq\.(".*?(?<!\\)"),'
                             r'pick_key\.gt\.(".*")\)\)', params["or"])
            assert m, params["or"]
            ct, ct2, pk = _unq(m.group(1)), _unq(m.group(2)), _unq(m.group(3))
            assert ct == ct2
            got = [r for r in got if r["commence_time"] is not None and
                   (r["commence_time"] < ct or (r["commence_time"] == ct and r["pick_key"] > pk))]
        off = int(params.get("offset", 0))
        return [dict(r) for r in got[off:off + int(params["limit"])]]
    return sb


def _rows(n, seed, nulls=0):
    rng = random.Random(seed)
    names = ["D'Andre Swift", 'Odd "Quote" Guy', "A, B", "Back\\slash", "Jalen Brunson", "Kenneth Walker III"]
    times = [f"2026-12-{d:02d}T{h:02d}:00:00+00:00" for d in range(10, 20) for h in (0, 1, 18)]
    out = [{"pick_key": f"{rng.getrandbits(64):016x}|Rec Yds|{rng.choice(names)}|Over|{rng.randint(1, 90)}.5",
             "commence_time": rng.choice(times[:6])} for _ in range(n)]   # few times: many ties
    for i in range(nulls):
        out.append({"pick_key": f"null{i}", "commence_time": None})
    return out


def test_keyset_matches_offset_paging():
    orig = core.sb
    try:
        for n, nulls in ((0, 0), (999, 0), (1000, 0), (2500, 0), (3001, 3)):
            rows = _rows(n, seed=n, nulls=nulls)
            log = []
            core.sb = _fake_db(rows, log)
            params = {"select": "pick_key,commence_time,result", "result": "in.(win,loss)", "order": ORDER}
            got = core._paged("props_outcomes", params, cap=50000)
            want = core._fake_offset = None
            log2 = []
            core.sb = _fake_db(rows, log2)
            want = core._paged("props_outcomes", {**params, "order": "commence_time.desc,pick_key.asc ",
                                                  }, cap=50000)   # trailing space: not the keyset order
            assert [r["pick_key"] for r in got] == [r["pick_key"] for r in want], n
            assert len(got) == n + nulls
            if n > 1000 and not nulls:
                assert any("or" in p for p in log) and not any("or" in p for p in log2)
                # Each later page carries the plain time bound the index can use.
                assert all(p["commence_time"][-1].startswith("lte.") for p in log if "or" in p)
    finally:
        core.sb = orig


def test_keyset_bound_keeps_the_callers_own_time_filter():
    log, orig = [], core.sb
    core.sb = _fake_db(_rows(1500, seed=3), log)
    try:
        core._paged("props_outcomes", {"select": "pick_key,commence_time", "order": ORDER,
                                       "commence_time": "gte.2026-12-01"}, cap=50000)
    finally:
        core.sb = orig
    assert log[0]["commence_time"] == "gte.2026-12-01"
    assert log[1]["commence_time"][0] == "gte.2026-12-01" and log[1]["commence_time"][1].startswith("lte.2026-12-1")


def test_keyset_needs_the_columns_and_no_other_or():
    assert core._selects("pick_key, commence_time,x", ("commence_time", "pick_key"))
    assert not core._selects("pick_key,sport", ("commence_time",))
    assert core._pgrst_quote('a"b\\c') == '"a\\"b\\\\c"'


def test_refused_keyset_filter_falls_back_to_offsets():
    rows = _rows(2500, seed=7)
    log = []
    good = _fake_db(rows, log)

    def picky(method, table, params=None, **k):
        if "or" in (params or {}):
            raise RuntimeError("400 bad filter")
        return good(method, table, params=params, **k)
    orig = core.sb
    core.sb = picky
    try:
        got = core._paged("props_outcomes", {"select": "pick_key,commence_time", "order": ORDER}, cap=50000)
    finally:
        core.sb = orig
    assert len(got) == 2500 and len({r["pick_key"] for r in got}) == 2500
