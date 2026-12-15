"""Reload helper files that changed on disk.

Streamlit re-runs app.py on every visit but keeps imported files in memory. After an
update, a helper such as learn.py could stay on its old version while core.py is new,
which is how Scan games crashed on a missing learn.book_weights. Each helper is
reloaded the first time this sees it in a process, and again whenever its file changes.
"""
import importlib
import os
import sys


def freshen(names):
    """Reload each loaded module in `names` (in order) that is new to us or changed. True if any did."""
    changed = False
    for name in names:
        mod = sys.modules.get(name)
        path = getattr(mod, "__file__", None)
        if mod is None or not path:
            continue
        try:
            mt = os.path.getmtime(path)
            if getattr(mod, "_fresh_mt", None) != mt:
                importlib.reload(mod)
                mod._fresh_mt = mt
                changed = True
        except Exception:
            pass
    return changed
