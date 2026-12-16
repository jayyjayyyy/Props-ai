"""Run every test in tests/ without pytest: python tests/run_all.py

Imports each tests/test_*.py and calls its test_* functions in file order,
the same way the files' own __main__ blocks do (about half the files have
none, so `python tests/test_x.py` alone runs nothing for them). New test
files are picked up automatically. Exits non-zero if any test fails.
"""
import glob
import importlib.util
import inspect
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def main(argv=None):
    os.chdir(ROOT)
    for p in (ROOT, HERE):
        if p not in sys.path:
            sys.path.insert(0, p)
    only = set(argv or [])
    failed, ran = [], 0
    for path in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
        name = os.path.basename(path)[:-3]
        if only and name not in only and name + ".py" not in only:
            continue
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            failed.append(f"{name} (import)")
            traceback.print_exc()
            continue
        tests = [(n, f) for n, f in vars(mod).items()
                 if n.startswith("test_") and inspect.isfunction(f) and f.__module__ == name]
        tests.sort(key=lambda t: t[1].__code__.co_firstlineno)
        for n, f in tests:
            ran += 1
            try:
                f()
            except Exception:
                failed.append(f"{name}::{n}")
                print(f"FAIL {name}::{n}")
                traceback.print_exc()
    print(f"{ran - len(failed)} passed, {len(failed)} failed")
    for f in failed:
        print("  FAILED", f)
    return 1 if failed or not ran else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
