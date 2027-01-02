---
name: data-quality
description: Validate Better Bets AI's sports feeds, historical logs, injury and lineup context, outcome grading, and database records.
---
# Data Quality

Use when changing ingestion, game logs, warehouse data, injury feeds, outcome grading, or Supabase persistence.

## Workflow
1. Trace each field to its authoritative source and retain source/time metadata.
2. Inspect `feeds.py`, `warehouse_store.py`, `grading.py`, `core.py`, `jobs/`, `supabase/`, and ingestion tests.
3. Validate identifiers, duplicate games, player/team aliases, season boundaries, time zones, nulls, stale records, and out-of-order events.
4. Distinguish missing data from zero production, a push, a void, a scratch, and a failed feed.
5. Reconcile saved outcomes against raw box scores and test idempotent grading/retries.
6. For Supabase changes, review RLS and run security/performance/health checks.

## Guardrails
- Never fill missing stats with guessed values.
- Do not grade unplayed/postponed games as losses.
- Keep historical source data immutable; corrections must be traceable.
