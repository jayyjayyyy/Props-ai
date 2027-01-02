---
name: code-auditor
description: Audit Better Bets AI changes for correctness, security, performance, compatibility, and regressions before merging.
---
# Code Auditor

Use before merging any engine, UI, data, API, database, or automation change.

## Workflow
1. Trace callers and consumers before changing shared schemas or helpers.
2. Inspect error handling, None/missing data paths, cache keys, concurrency, memory use, and API rate limits.
3. Check escaping and sanitization for HTML/JS, authentication boundaries, secrets, and Supabase RLS.
4. Add focused tests, run `python tests/run_all.py`, and run the repository compile check.
5. Inspect CI, changed-file scope, and the complete diff; fix regressions before merge.
6. Prefer small reversible commits and feature branches over direct production edits.

## Guardrails
- Never expose service-role keys or secrets to clients or logs.
- Never disable security checks just to make a test pass.
- Never merge while required checks are failing or unresolved.
