"""Run read-only rolling validation for relation-aware same-game prop dependence.

Example:
python scripts/validate_relation_dependence.py \
  --cutoff 2027-01-03T00:00:00Z \
  --fold 2026-12-20T00:00:00Z/2026-12-24T00:00:00Z \
  --fold 2026-12-24T00:00:00Z/2026-12-28T00:00:00Z \
  --fold 2026-12-28T00:00:00Z/2027-01-03T00:00:00Z

The exporter reads existing Supabase rows only. No data is written and no
production probability or simulation path is modified.
"""
import argparse
import json
from datetime import datetime, timezone

import sim_relation_dependence
from scripts.export_sim_dependence import load_from_supabase


def _parse_fold(value):
    parts = str(value).split("/", 1)
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("fold must be TRAIN_END/TEST_END")
    try:
        train_end = datetime.fromisoformat(parts[0].replace("Z", "+00:00"))
        test_end = datetime.fromisoformat(parts[1].replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("fold timestamps must be ISO-8601") from exc
    if train_end.tzinfo is None:
        train_end = train_end.replace(tzinfo=timezone.utc)
    if test_end.tzinfo is None:
        test_end = test_end.replace(tzinfo=timezone.utc)
    if test_end <= train_end:
        raise argparse.ArgumentTypeError("TEST_END must be after TRAIN_END")
    return {"train_end": train_end.isoformat(), "test_end": test_end.isoformat()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", default=datetime.now(timezone.utc).isoformat())
    parser.add_argument("--fold", action="append", type=_parse_fold, default=[],
                        help="rolling fold TRAIN_END/TEST_END; repeat for more folds")
    parser.add_argument("--min-events", type=int, default=30)
    parser.add_argument("--shrink-k", type=float, default=40.0)
    parser.add_argument("--bootstrap-draws", type=int, default=2000)
    parser.add_argument("--output", help="optional JSON output path")
    args = parser.parse_args(argv)
    if not args.fold:
        parser.error("at least one --fold TRAIN_END/TEST_END is required")
    cutoff = datetime.fromisoformat(args.cutoff.replace("Z", "+00:00"))
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    if any(datetime.fromisoformat(fold["test_end"]) > cutoff for fold in args.fold):
        parser.error("cutoff must be at or after every test_end")

    _, outcomes, source_counts = load_from_supabase(cutoff.isoformat())
    report = sim_relation_dependence.evaluate_relation_joint_folds(
        outcomes, args.fold, min_train_events=args.min_events,
        shrink_k=args.shrink_k, bootstrap_draws=args.bootstrap_draws)
    result = {
        "cutoff": cutoff.isoformat(),
        "source_counts": source_counts,
        "folds": report["folds"],
        "limitations": report["limitations"],
        "production_safe": False,
    }
    rendered = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
