import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import auto_backfill as ab

def harness(marker=None, fail_units=(), clock_step=0):
    store = {ab.MARKER_KEY: json.dumps(marker)} if marker else {}
    calls = []
    t = [0.0]
    def clock():
        t[0] += clock_step
        return t[0]
    def run_chunk(league, end):
        unit = f"{league}:{(ab.date(2026,12,14)-end).days//7}"
        calls.append(unit)
        if unit in fail_units:
            return {league: {"games": 1, "player_rows": 2, "failures": 1}}
        return {league: {"games": 3, "player_rows": 30, "failures": 0}}
    def prior(unit="prior"):
        calls.append(unit)
        if unit in fail_units: raise RuntimeError("boom")
        return 591
    done = ab.maybe_run(store.get, store.__setitem__, run_chunk, prior,
                        budget_s=100, clock=clock, today=ab.date(2026,12,15),
                        log=lambda *a: None)
    return store, calls, done

# fresh: runs prior + chunks until budget (clock jumps past budget after 1st check)
store, calls, done = harness(clock_step=30)
assert done[0] == "prior" and len(done) >= 2, done
m = json.loads(store[ab.MARKER_KEY])
assert m["anchor"] == "2026-12-14" and m["done"] == done  # yesterday ET

# all done: no work
full = {"anchor": "2026-12-14", "done": ab.work_units()}
store, calls, done = harness(marker=full)
assert calls == [] and done == []

# failure: chunk not marked, skipped this pull, the rest still run
store, calls, done = harness(fail_units={"NBA:0"})
assert "prior" in done and "NHL:0" in done and "NBA:0" not in done, done
assert "NBA:0" not in json.loads(store[ab.MARKER_KEY])["done"]

# exception in prior: prior not marked, chunks still run, no raise
store, calls, done = harness(fail_units={"prior"})
assert "prior" not in done and "NBA:0" in done

# resume: skips done units
part = {"anchor": "2026-12-14", "done": [u for u in ab.work_units() if u.startswith("prior")] + ["NBA:0"]}
store, calls, done = harness(marker=part, clock_step=30)
assert calls[0] == "NHL:0", calls

print("auto_backfill tests passed")

