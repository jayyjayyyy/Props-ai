"""Alert worker one-shot path stays offline-safe."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import alert_worker  # noqa: E402


def test_worker_once_uses_sample_when_supabase_is_off(monkeypatch=None):
    os.environ["DEMO"] = "1"
    result = alert_worker.loop(once=True)
    assert result["sample"] is True
    assert result["rows"] >= 1
    os.environ.pop("DEMO", None)
