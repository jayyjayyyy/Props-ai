"""v3 compressed boards: exact round trip, old formats untouched, and
broken payloads degrade to an empty board (never a crash)."""
import base64
import json
import zlib

import board_pack as bp
from tests.test_board_payload_compact import _row  # noqa: E402


def test_v3_roundtrip_exact_and_smaller():
    rows = [_row(i) for i in range(40)]
    env = bp.pack_board_rows(json.loads(json.dumps(rows)))
    z = bp.compress_board_rows(env)
    assert z["v"] == 3 and set(z) == {"v", "z"}
    assert len(json.dumps(z)) < len(json.dumps(env)) / 2
    assert bp.unpack_board_rows(z) == rows
    assert bp.unpack_board_rows(json.loads(json.dumps(z))) == rows


def test_old_formats_pass_through():
    rows = [_row(1)]
    assert bp.compress_board_rows(rows) is rows  # list passthrough stays plain
    assert bp.unpack_board_rows(rows) == rows
    assert bp.unpack_board_rows(bp.pack_board_rows(json.loads(json.dumps(rows)))) == rows


def test_broken_v3_is_empty_not_crash():
    assert bp.unpack_board_rows({"v": 3, "z": "not base64!!"}) == []
    assert bp.unpack_board_rows({"v": 3, "z": base64.b64encode(b"junk").decode()}) == []
    nested = {"v": 3, "z": base64.b64encode(zlib.compress(
        json.dumps({"v": 3, "z": "x"}).encode())).decode()}
    assert bp.unpack_board_rows(nested) == []
