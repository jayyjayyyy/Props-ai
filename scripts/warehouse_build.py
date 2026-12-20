"""Build the history warehouse release from the Dec 17 archive.

    python scripts/warehouse_build.py build SRC_DIR OUT_DIR
    python scripts/warehouse_build.py verify OUT_DIR DOWNLOAD_DIR

build reads the archive's files (games_<L>.jsonl.gz, players_<L>.jsonl.gz,
summary_players.jsonl.gz, summary_teams.jsonl.gz, as written by
scripts/history_archive.py) and writes them split for on-request reads:
one games and one players file per league and season, one season-averages
and one team file per league, and manifest.json (rows, bytes, sha256).
Rows are copied unchanged. Every input row lands in exactly one output file
(the counts are checked). verify re-reads a downloaded copy against the
manifest. See warehouse_store.py for the reading side.
"""
import gzip
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from history_archive import LEAGUES, season_of_date  # noqa: E402
import warehouse_store as ws  # noqa: E402


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _rows(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                yield json.loads(line)


class _Writers:
    def __init__(self, out_dir):
        self.out_dir, self.fh, self.n, self.meta = out_dir, {}, Counter(), {}

    def write(self, name, row, **meta):
        if name not in self.fh:
            self.fh[name] = gzip.open(os.path.join(self.out_dir, name), "wt", encoding="utf-8",
                                      compresslevel=9)
            self.meta[name] = meta
        self.fh[name].write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
        self.n[name] += 1

    def close(self):
        for f in self.fh.values():
            f.close()


def build(src, out, log=print):
    os.makedirs(out, exist_ok=True)
    w = _Writers(out)
    seen = Counter()
    for league in LEAGUES:
        g = os.path.join(src, f"games_{league}.jsonl.gz")
        if os.path.exists(g):
            for r in _rows(g):
                season = r.get("season_year")
                if season is None:
                    season = season_of_date(league, r.get("game_date"))
                seen[("games", league)] += 1
                w.write(ws.file_name("games", league, season), r, kind="games", league=league,
                        season=int(season))
        p = os.path.join(src, f"players_{league}.jsonl.gz")
        if os.path.exists(p):
            for r in _rows(p):
                season = season_of_date(league, r.get("game_date"))
                seen[("players", league)] += 1
                w.write(ws.file_name("players", league, season), r, kind="players", league=league,
                        season=int(season))
    for src_name, kind in (("summary_players.jsonl.gz", "avgs"), ("summary_teams.jsonl.gz", "teams")):
        path = os.path.join(src, src_name)
        if os.path.exists(path):
            for r in _rows(path):
                league = str(r.get("league")).upper()
                seen[(kind, league)] += 1
                w.write(ws.file_name(kind, league), r, kind=kind, league=league)
    w.close()
    files = {}
    for name, meta in sorted(w.meta.items()):
        path = os.path.join(out, name)
        files[name] = {**meta, "rows": w.n[name], "bytes": os.path.getsize(path), "sha256": _sha256(path)}
    written = Counter()
    for name, m in files.items():
        written[(m["kind"], m["league"])] += m["rows"]
    if written != seen:
        raise SystemExit(f"row counts do not match: read {dict(seen)} wrote {dict(written)}")
    man = {"version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
           "source": os.path.basename(os.path.abspath(src)), "files": files,
           "rows_by_kind": {f"{k}|{lg}": n for (k, lg), n in sorted(seen.items())}}
    with open(os.path.join(out, ws.MANIFEST), "w") as fh:
        json.dump(man, fh, indent=1, sort_keys=True)
    log(f"{len(files)} files, {sum(m['rows'] for m in files.values()):,} rows, "
        f"{sum(m['bytes'] for m in files.values()) / 1e6:.1f} MB")
    return man


def verify(out, dl, log=print):
    man = json.load(open(os.path.join(out, ws.MANIFEST)))
    bad = []
    for name, m in man["files"].items():
        path = os.path.join(dl, name)
        if not os.path.exists(path) or _sha256(path) != m["sha256"]:
            bad.append(f"{name}: missing or checksum differs")
            continue
        n = sum(1 for _ in _rows(path))
        if n != m["rows"]:
            bad.append(f"{name}: {n} rows, manifest says {m['rows']}")
    if bad:
        raise SystemExit("verify failed:\n" + "\n".join(bad))
    log(f"verified {len(man['files'])} files")


def main(argv):
    if len(argv) == 4 and argv[1] == "build":
        build(argv[2], argv[3])
    elif len(argv) == 4 and argv[1] == "verify":
        verify(argv[2], argv[3])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
