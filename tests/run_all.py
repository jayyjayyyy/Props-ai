"""Run every test in tests/ without pytest: python tests/run_all.py

Imports each tests/test_*.py and calls its test_* functions in file order,
the same way the files' own __main__ blocks do (about half the files have
none, so `python tests/test_x.py` alone runs nothing for them). New test
files are picked up automatically. Exits non-zero if any test fails.

It also byte-compiles every Python module in the repo (root, jobs/, bsim/,
scripts/, tools/, tests/) itself, so the CI workflow's hand-maintained
py_compile list can never go stale and silently skip a new module -- that
list was already missing ui_guard.py, history_*.py and shadow_trainer.py.
"""
import glob
import importlib.util
import inspect
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# Tests never read the real GitHub warehouse (tests/test_warehouse_store.py
# turns it back on against a fake release).
os.environ["WAREHOUSE_OFF"] = "1"


def compile_all():
    """Syntax-check every module; returns a list of failure labels."""
    failed = []
    patterns = ("*.py", "jobs/*.py", "bsim/*.py", "scripts/*.py",
                "tools/*.py", "tests/*.py", "api/*.py")
    for pat in patterns:
        for path in sorted(glob.glob(os.path.join(ROOT, pat))):
            try:
                with open(path, "rb") as fh:
                    compile(fh.read(), path, "exec")
            except Exception:
                failed.append(f"compile {os.path.relpath(path, ROOT)}")
                traceback.print_exc()
    return failed


def main(argv=None):
    os.chdir(ROOT)
    for p in (ROOT, HERE):
        if p not in sys.path:
            sys.path.insert(0, p)
    only = set(argv or [])
    compile_failed = compile_all()
    # Tests never read the live history warehouse. With a GitHub token in the environment
    # (GITHUB_TOKEN / GH_TOKEN) and network access, warehouse_store would download the real
    # release and five tests saw real seasons instead of their fixtures; on CI the request
    # happened to fail, so they passed there. A test that wants data passes its own get=.
    try:
        import warehouse_store as _ws

        def _no_network(*_a, **_k):
            raise RuntimeError("tests do not read the live warehouse")
        _ws._get = _no_network
    except Exception:
        pass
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
            ran += 1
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
    print(f"{ran - len(failed)} passed, {len(failed) + len(compile_failed)} failed")
    for f in compile_failed + failed:
        print("  FAILED", f)
    return 1 if failed or compile_failed or not ran else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
