# Supabase schema, in phone-sized chunks

`supabase/schema.sql` is the full schema in one file. This folder is the
same SQL split into pieces small enough to paste into the Supabase SQL
editor from a phone, one at a time. Concatenating chunks 01-12 (minus
their header comments) reproduces `supabase/schema.sql` exactly --
a test (`tests/test_honest_adoption_phone.py`) verifies that, so the two
can never drift apart silently.

## Order

1. **`00-preflight.sql` first -- this is a gate, not a formality.**
   It is 5 read-only duplicate checks. Every query must return **zero
   rows** before the chunks run, because the unique indexes in the
   chunks cannot be created while duplicates exist. If a query returns
   rows, dedupe that table (keep the newest / graded row) and re-run
   preflight until all 5 are clean. A query erroring because its table
   does not exist yet is fine -- the chunks create it empty.
2. Then **`01` through `12` in order**, one file at a time:

   | Chunk | Contents |
   |---|---|
   | 01-settings-and-picks | props_settings, props_picks |
   | 02-picks-columns | props_picks add-column pass |
   | 03-outcomes | props_outcomes |
   | 04-board-and-snapshots | props_board, props_snapshots |
   | 05-bets | props_bets |
   | 06-tickets-and-watchlist | props_tickets, props_watchlist |
   | 07-watchlist-and-tracked-games | watchlist/tracked-games columns |
   | 08-hist-lines | props_hist_lines, props_game_results |
   | 09-game-results-columns | game-results columns, props_player_game_logs |
   | 10-player-game-logs-columns | player-game-logs columns, props_player_priors |
   | 11-player-priors-and-indexes | player-priors columns, indexes |
   | 12-rls-and-grants | RLS enable + revoke/grant on all tables |
| 13-execution-price | seen_price/seen_book/executed_at on bets+tickets (only needed if 01-12 ran before Dec 15, 2026; fresh installs get it from 05/06) |
| 14-schedule | OPTIONAL: Supabase starts the odds pull and morning grading on time (pg_cron); needs a GitHub token saved in Vault first, see the chunk's header |
| 15-bettingpros | OPTIONAL: table for BettingPros projections saved by jobs/bp_pull.py (collection only; tested by scripts/bp_eval.py) |

## Phone paste rules (each chunk header repeats these)

- **Clear the editor completely before pasting each chunk.** Leftover
  text from the previous chunk is the #1 cause of paste errors.
- **Check the very end of the paste for a stray extra `)`.** If there is
  a lone `)` after the last `;`, delete it before running -- it is a
  paste artifact, not part of the chunk, and it will error.
- Run one chunk, check it succeeded, then move to the next. Everything
  is idempotent (`if not exists` throughout), so re-running a chunk
  that already succeeded is safe -- if you lose track of where you were,
  start again from 01 rather than guessing.
- Do not skip chunk 12: it turns on row-level security and revokes
  anon/authenticated access on every table. The app/jobs use the
  secret/service key server-side only.
