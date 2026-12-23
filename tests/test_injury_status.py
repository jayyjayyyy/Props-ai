"""Conservative injury-status and confirmed-lineup gate regressions."""

import core


def test_ruled_out_statuses_block():
    for status in ("Out", "Out for season", "Doubtful", "Suspended",
                   "Injured Reserve", "IR", "Inactive", "PUP", "NFI"):
        assert core.status_kind(status) == "out", status


def test_uncertain_statuses_wait_for_news():
    for status in ("Questionable - ankle", "Day-To-Day", "Game Time Decision",
                   "GTD", "Pending", "Limited participation"):
        assert core.status_kind(status) == "pending", status


def test_known_available_statuses_pass():
    for status in ("Active", "Available", "Healthy", "Cleared",
                   "Full Participation", "No Injury", ""):
        assert core.status_kind(status) == "ok", status


def test_unrecognized_nonempty_status_fails_closed():
    for status in ("Reserve/Futures", "Status TBD", "Provider-specific status"):
        assert core.status_kind(status) == "pending", status


def test_status_input_is_normalized_safely():
    assert core.status_kind(None) == "ok"
    assert core.status_kind("  QUESTIONABLE  ") == "pending"
    assert core.status_kind({"unexpected": "shape"}) == "pending"
