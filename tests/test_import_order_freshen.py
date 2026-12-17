"""Regression: PR #93 added logutil.redact; app.py imported it BEFORE freshen()
reloaded the cached old logutil, so Streamlit crashed with ImportError on deploy."""
import os, re
SRC = open(os.path.join(os.path.dirname(__file__), "..", "app.py")).read()

def test_freshen_before_helper_name_imports():
    fresh = SRC.index('freshen.freshen(("logutil"')
    assert SRC.index("\n    from logutil import redact") > fresh
    # no local-module from-import may precede the first freshen call
    head = SRC[:fresh]
    local = re.findall(r"^from (\w+) import", head, re.M)
    assert not [m for m in local if m not in ("collections", "datetime")], local

def test_redact_import_has_fallback():
    block = SRC[SRC.index("\n    from logutil import redact"):SRC.index("for _mod in (core,):")]
    assert "except Exception" in block and "def redact" in block

def test_all_app_modules_freshened_or_reloaded():
    imported = set(re.findall(r"^(?:import|from) (\w+)", SRC, re.M))
    local = imported - {"hashlib","json","os","re","requests","zlib","numpy","pandas","streamlit","collections","datetime","importlib","freshen","concurrent"}
    covered = set(re.findall(r'"(\w+)"', SRC[SRC.index("freshen.freshen"):SRC.index("from core import *")]))
    covered |= {"core", "model", "share", "bsim"}  # explicit mtime reload loops
    assert local <= covered, local - covered
