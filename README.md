# Better Bets AI
Betting AI built with Streamlit.

## How it works
Three pages along the top, each with a short row of views:
- **🏟️ Games**: Tonight (default landing view and nightly prop board), Explore, Streaks (hot and cold runs, hit rates, milestones, defense, team form and records against the line), Live & final (scores, projected total, live props, box scores), Close calls.
- **🎟️ My bets**: Slip & parlay, Live bets (every placed bet tonight, scored live), Recap, Record.
- **🧰 Tools**: Scan, Check a prop, Analyze a bet, Sim. **⚙️** is Settings.

Passcode: set `APP_PIN` in the Streamlit secrets, or `APP_LOCK = "off"` to run with no passcode
(only safe when the app itself is private in Streamlit's sharing settings).

1. **Tonight** lists the day's games (free call, no API credits).
2. Tap a game: every player's over/under fair chance, every book's best price, and each
   side run through **the 5 gates**:
   - **Lineup** – questionable = *NO BET – PENDING NEWS*; NHL goalies must be confirmed.
   - **Price** – at least +2.5% EV and the market not moving against it (shows the price
     needed, incl. max Kalshi cents after fees, when it fails).
   - **Matchup** – last 10, home/away split and this season vs tonight's opponent vs break-even.
   - **Situation** – back-to-backs, wind/rain/cold.
   - **Risk** – devil's-advocate list + ¼ Kelly sizing capped at 2 units.
   **📺 Live** (side menu) shows live scores and full player box scores for any game, from ESPN's
   free feed (no odds credits). It refreshes itself every 15 seconds. Each game also tracks its player
   props live: your placed bets, the board's PLAY/HIGH picks or every prop, with his number now vs
   the line, a progress bar, what he still needs and whether he's on pace.
3. ✅ PLAY = passes all 5. 🔥 HIGH % = high market chance and clears matchup + situation, but
   the price is short. Both are logged and graded in the track record (with closing line value).

## Files
- `model.py` – the stats model (from PropEdge): a second opinion from each player's own games.
- `share.py` – shareable pick-card images.
- `core.py` – the engine: odds, fair prices, ESPN data, the 5 gates, tracking, alerts.
- `app.py` – the Streamlit app (what the Android app opens).
- `api/server.py` + `pwa/` – mobile-first PWA and FastAPI JSON/SSE layer. Streamlit stays fully usable beside it.
- `wave1.py` – bonus-bet conversion, profit-boost EV / Kelly, no-vig fair odds, snapshot line movement, graded-bet diagnostics.
- `bsim_wire.py` + `ui_bsim.py` – Player Research alt ladders, full-roster SGP joints, What-If re-sims, and Experimental live re-sim. Simulator coefficients stay in `bsim/`.
- `live_pbp.py` – ESPN play-by-play scoring ticker and Kalshi win prices for the Live tab.
- `scripts/alert_worker.py` – free Kalshi/Polymarket polling, Odds API bursts only in the pre-tip window, ntfy alerts.
- `jobs/pull.py` + `.github/workflows/pull-odds.yml` – scheduled odds pulls every 30 min
  (8 AM–1 AM ET): opening and pre-game boards for every game, line-movement snapshots,
  push alerts for new PLAY / HIGH % bets, auto-grading.
- `bg_refresh.py` – **Refresh tonight's board** runs here on its own thread, so opening a game or changing pages doesn't stop it
- `streaks.py` – the Streaks page (NBA, NHL, NFL), from stored box scores and saved boards; no odds credits
- `lineup_auto.py` – lineup and weather check about an hour before each game, run by both scheduled jobs; Explore and Research show it
- `propline.py` + `jobs/propline_trial.py` + `.github/workflows/propline-trial.yml` – paper-only 14-day test of a second
  odds feed. Off until the `PROPLINE_API_KEY` GitHub secret is set (free key from prop-line.com)
- `rush_under.py` – paper-only record of NFL rushing yards Unders at real prices
- `jobs/live.py` + `.github/workflows/live-monitor.yml` – live monitor every 10 min in game hours
  (5 PM–3 AM ET, plus Sunday afternoons): late-scratch pushes before tip for your bets and PLAY/HIGH
  picks, pushes when a placed bet locks, busts or goes void mid-game,
  grades finished games within ~10 minutes of the final, and retrains the sim's calibration on them.
  No odds credits; same `SUPABASE_URL`, `SUPABASE_KEY`, `NTFY_TOPIC` secrets.
- `jobs/grade.py` + `.github/workflows/grade-bets.yml` – grading only, every morning at 9 AM and noon ET:
  finished picks, placed bets and saved tickets, plus each finished game's board for learning. No odds
  credits; uses the same `SUPABASE_URL` and `SUPABASE_KEY` secrets.

## PWA + API (optional, beside Streamlit)
The Streamlit app is unchanged as the main product. The PWA is a faster phone shell over the same boards.

```bash
pip install -r requirements.txt
uvicorn api.server:app --host 0.0.0.0 --port 8000
```

Open http://127.0.0.1:8000. Without `SUPABASE_URL` / `SUPABASE_KEY` the API serves a labeled sample board so the UI still works. Live scores come from ESPN; if that feed is down the Live tab stays empty instead of inventing a score. Explore loads `/api/board` once per sport and filters in the browser. Live viewers share one cached snapshot (~11s). The service worker keeps the last good board for offline use.

Read-only Kalshi fill sync (Tracker / Record → **Sync Kalshi Bets**) needs `KALSHI_API_KEY_ID` and `KALSHI_PRIVATE_KEY_PEM` or `KALSHI_PRIVATE_KEY_PATH` in Streamlit secrets or the environment. Use a read-scope key. The app never places orders. Unconfigured keys show a setup hint and do not crash.

Alert worker (free exchange polls all night; The Odds API only from 90 to 60 minutes before tip by default):

```bash
python3 scripts/alert_worker.py
# one pass: python3 scripts/alert_worker.py --once
```

It reuses `NTFY_TOPIC`. `ALERT_WINDOW_START_MIN` / `ALERT_WINDOW_END_MIN` change the burst window.

Wave 1 tools also live in Streamlit under Tools → Promo converter / Line movement, and Tracker / Record show sportsbook, odds-band, time-before-start, and stake diagnostics.

## Two opinions on every prop
- **Market** (core.py): sharp-weighted, no-vig fair price across books.
- **Stats model** (model.py): recency-weighted projection, last 5/10/two seasons, home/away,
  vs this opponent, defense vs position against the league average, minutes/ice-time/NFL snap
  trend, weather, starting goalie/pitcher (MLB batter vs pitcher), NBA starting five, injuries.
  Also: game environment (implied team total from spread + total × his share of team scoring,
  adjusted for teammates out), volume models (3PA × 3P%, shots × shooting %, targets × catch
  rate), blowout risk on big spreads, rest/travel (back-to-back, 3-in-4, road trips, altitude)
  and key opposing defenders out, back-from-injury minutes limits, teammates returning, shooting
  luck (true shooting vs normal), NHL power-play unit and line (from box-score ice time) and NFL
  target share / air yards (nflverse weekly stats). The Matchup gate needs the model to clear break-even too.
- **Learning**: every pick stores each check's number. Check weights are chosen on older picks
  and kept only when they improve a held-out slice (80+ training picks). Probabilities are
  calibrated per sport and per market as results come in, then mixed 20% model / 80% books.
  That share does not grow with the number of graded bets; it moves only when a held-out
  slice of results shows a different mix scores better. **Check a prop** runs it on any player and line.
- **Curves checked on real seasons**: NBA points price on a lopsided curve (a scorer's median night is below
  his average; the bell curve said Over about 4 points too often), and NFL passing, rushing and reception
  projections are pulled toward a normal game (high projections ran 6-7% hot). SIM_REVIEW.md has the numbers.
- **Teammates out (NBA)**: a missing player's recent production is shared out across the players
  left (usage vacancy), fitted and checked on four seasons of box scores; it beat the old flat
  +2% per teammate about 2-3x on held-out seasons (SIM_REVIEW.md). Other sports keep the flat bump.
  Each absent player counts for the share of the teammate's last 20 games he played in, so a player out
  for weeks (already in everyone's recent numbers) adds nothing.
  NFL: a runner out lifts his teammates' rush yards, receivers out trim the quarterback's passing, and
  pass-catchers get no bump; NHL skaters get none (the old flat bump made both worse on past seasons).
  NBA: a teammate's first game back trims the others by what he brings back.
- **Players and teammates out** (`learn.fit_player_bias`): adaptive corrections learned from graded
  boards and kept only when the newest 30% of games say they help: an offset per player and market for
  players who keep beating or missing their numbers (empirical-Bayes shrunk, so a short streak barely
  moves him), one per count of teammates out (1, 2, 3+), and one per specific absent player for how his
  teammates' props actually ran when he sat (on top of the measured effect), and one per specific
  opponent out (a missing stopper or rim protector). Applied before the market guard. A teammate coming
  back is measured the same way as one going out (with vs without him).
  Recent games count more (60-day half-life). The same layers are also learned on the full-roster
  sim's own chance and applied to the sim before it is blended in: the sim moves minutes when someone
  sits but not usage, and graded results teach it which absences it misprices.
- **Nightly check** (`judge.py`, docs/NIGHTLY_CHECK.md): each morning last night is scored against the books and
  against the week before, group by group and learning step by learning step. A group that clearly loses to the
  books is paused (it shows the books' number) until newer games clear it. Gemini writes the summary.
- **Justin's profile** (the default) is a set of hard checks on every card: the model has to
  beat the Kalshi ask after fees, player props need a 70% model, last-5 / last-10 / season
  have to clear the live line, head-to-head defaults to 55%, a top-10 defense fails an over,
  and a player just back from injury is a no. NHL player props are off. Switch to
  **Standard** in the sidebar for the original five gates.

## Scheduled pulls + alerts setup
GitHub → Settings → Secrets and variables → Actions → **Secrets**:
`ODDS_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY` (secret key), `NTFY_TOPIC` (alerts, optional).
Alerts: install the free **ntfy** app and subscribe to the same topic name.
Pulls also push **Best prices** in the last 45 minutes before the start (one per bet; turn off in ⚙️ Settings → Phone alerts). The rule
is still a test (`price_first.py`), not PLAYs.
Optional **Variables**: `PULL_SPORTS` (default `NBA,NHL,NFL,MLB`; add `NCAAB,NCAAF` for college), `PROPS_EVERY_MIN` (360),
`PREGAME_MIN` (45), `PULL_TEAM_PROPS` (0), `PULL_MARKETS_<SPORT>`, `MIN_CREDITS` (1500 – stops pulling below this), `MIN_PROB` (60),
`ALERT_HIGH` (1), `PULL_SHARP` (1), `PULL_EXCHANGES` (1 since Dec 17 2026: adds the exchange books to the named-book list; set 0 to save credits), `PULL_ALTS` (0).

## How the probabilities are built
- **Odds** – The Odds API: US books, plus Pinnacle (toggle) and exchanges like Kalshi/Novig (toggle).
- **Power no-vig** – removes the books' cut the way books actually charge it (more on longshots).
- **Sharp weighting** – Pinnacle and exchanges count more in the consensus.
- **Stale filter** – drops any book price that hasn't updated in N minutes.
- **Off-market feeds** – a book whose numbers sit 8+ points from the other books on six or more
  lines of one board (a mismatched or broken feed, not an opinion) is left out of that board's
  fair chances, separately for player props and team lines.
- **Line matching** – books hanging different lines (265.5 vs 270.5) are converted to the same line, so every book counts.
- **EV** – fair probability vs the best available sportsbook price.
- **Alt lines** (toggle) – every line books hang feeds one market projection per player.
- **Learning** – books are re-weighted against the other books on the same bets, and the stats
  model's share is picked per sport; both are kept only when the newest graded bets agree.
  Probabilities are corrected by how they've actually hit.
  To save the sim's chance with each of your picks, add three columns once in Supabase's SQL editor:
  `alter table props_picks add column if not exists market_prob real, add column if not exists sim_prob real, add column if not exists sim_runs integer, add column if not exists p_canonical real, add column if not exists p_cal real, add column if not exists raw_sim_prob real, add column if not exists cal_key text;`
  Until then picks still save: the same final/calibrated/raw-sim probabilities ride in `book_probs` under `_meta_` keys, so no setup is required.
- **Matchup extras** – splits without injured teammates, defense vs position (box scores),
  pace (market total vs the teams' average).
- **Parlays** – same-game legs are simulated together with estimated correlations.

## What else it checks
- Explore has a **Positive EV** quick filter to isolate props with positive expected value, separately from the stricter five-gate PLAY verdict.
- Explore cards show a transparent **BetScore (1–100)** built from model chance, EV, L5/L10 hit rate, matchup grade, venue split, and book consensus. Sort Explore by BetScore, or use the **Discrepancies / +EV** chip when books hang different lines or a price is +EV.
- Player Research can compare other players in the same game, market and side using each player's own posted line and recent hit-rate sample.
- Player Research adds stackable situational splits (venue, rest, minutes floor, with/without a teammate), a historical accuracy pill from graded `props_outcomes`, a book odds comparison with no-vig fair odds and edge, and correlated teammate props with one-tap + Parlay.
- Slip & parlay has **Quick Build** (2–8 legs, Standard / SGP / SGPx) and a stake → combined odds / break-even / payout calculator. Live bets and the tracker show a progress bar with current stat vs line and % of the target.
- Injuries, game info, back-to-backs and news (ESPN), weather at kickoff (Open-Meteo).
- **Line movement** – opening vs current fair odds and lines (needs Supabase).
- **Recent form** – each player's last 10 games vs the line (ESPN game logs).
- **AI breakdown** – Gemini + Google Search for lineups, practice reports, sharp money, matchups.
- **Ask AI** on each Explore card and on the Research view answers questions about that prop. It uses the same `GEMINI_API_KEY` (Streamlit secret or environment variable). With no key, in demo mode, or if Gemini doesn't answer, it answers from the prop's stored stats and 5-gate reasons.

## Track record (needs Supabase)
Every pick shown is logged, auto-graded from ESPN final scores/box scores, and scored for
calibration (hit rate vs predicted, Brier score, ROI, per-market and per-book accuracy).

## Secrets
Streamlit secrets (or environment variables). Nothing secret belongs in the repo or in a URL.

```toml
ODDS_API_KEY = "..."          # The Odds API. Also settable from the app, which stores it in Supabase.
GEMINI_API_KEY = "..."
SUPABASE_URL = "https://<project>.supabase.co"
SUPABASE_KEY = "..."          # the secret key, server-side only
APP_PIN = "..."  # set your own passcode; never commit a real one               # passcode for the lock screen. Set a new one; the old one was in the app.
# APP_PIN_HASH = "..."        # optional SHA-256 hex of the passcode, instead of APP_PIN
# APP_SESSION_SECRET = "..."  # optional key for "Keep me signed in"; without it a random key is kept in Supabase
NTFY_TOPIC = "..."            # optional phone alerts
```

The Odds API key and the Supabase key are read from the environment first, then from Streamlit secrets.
They are not hardcoded. The Supabase key is sent only as the REST `apikey` header (and `Authorization`
when it is a JWT). Rotate `APP_PIN` and consider rotating the Supabase key, because both the old
passcode and a built APK used to be in this repository. Git history still has them.

**Keep me signed in** (on the lock screen, on by default) gives that device a signed cookie, so the app
opens without the passcode for 90 days, counted again from each visit. The cookie holds an expiry and a
signature, never the passcode. ⚙️ Settings → Sign in has **Sign out** (this device) and **Sign out on all
devices**; changing the passcode also signs every device out.

## Vantic-style read
Every pick now also shows a plain verdict (Strong play / Solid play / Lean / Wait on news / Pass),
a 1–10 conviction score, the edge (true % minus the % the odds imply) and EV per 1 unit staked.
The **🧾 Analyze a bet** tab takes a typed bet, a parlay or a slip screenshot and gives that read
for each leg plus the whole ticket, with key factors and risks. Slip photos need the Gemini key.

**📝 Place bet** (under the legs in the 🎰 Parlay tab) saves the parlay you're about to bet, with the odds,
stake and book. It only records it in the app; nothing goes to a sportsbook. The morning grading checks each
leg against the box scores, the ticket's result shows in 📈 Record → My tickets, and every graded leg feeds
the learning. Underdog pick'em legs can't be matched to a game yet, so they're saved but not graded.

## Team rating model (teams.py)
Spreads, moneylines and game totals get their own model, like Vantic's rating model:
recency-weighted scoring margin adjusted for home court and schedule strength (regressed toward
average early in the season), plus back-to-backs and key players out who have been playing. Totals use pace: NBA/college
basketball possessions per game from box scores times points per 100 possessions, blended with each
team's scoring environment vs the league (every sport).
Its chance is shrunk halfway to the market's no-vig % to give the "true %" used for the edge.

## Game simulation, team props, your own weights (Dimers / Rithmm-style)
- **Game simulation** (`sim.py`): every game is played 10,000 times from the team model (margin and
  total). Each run sets both team scores, the first half / quarter and every player's line, so props,
  team totals and spreads agree with each other. Player stats rise and fall with their team's scoring,
  starters lose minutes in bigger-than-usual blowouts, and NFL teams that are well ahead run more and
  pass less. The sim's chance shows as 🎲 on each pick and counts 25% in the stats model's number for props.
  The game script is the team model blended toward the books' main spread and total (Pinnacle and
  the exchanges first, Kalshi's quote when attached; learned weight, prior 80% market). The model's
  spread of results, home edge and half-life per league are fitted from three seasons of final scores
  in the history warehouse (`game_cal.py`, refit weekly; early in a season a team's rating starts from
  last season's instead of the league average). Underdog's pick'em lines ride in the market
  consensus as a low-weight line source (`underdog_feed.py`, `UD_LINES=0` to turn off).
  Same-game parlays are priced from the same runs (each leg keeps its own chance).
- **Team props**: team totals plus 1st-half / 1st-quarter lines (NHL: 1st period), priced by the team
  model, graded from ESPN's period scores. Toggle **Include team props** in the sidebar. Scheduled
  pulls include them unless the `PULL_TEAM_PROPS` variable is `0` (needs the variable added to the workflow).
- **Check weights** are built in (`model.BASE_W`, `core.SIM_W`), set from graded games on Dec 25 2026. The
  learning still adjusts them per sport and market when held-out games agree. There are no sliders.
- **Minutes / role what-if** (Check a prop): set his expected minutes (NBA/NCAAB/NHL ice time) or a
  role change (other sports) and the model re-projects him.
- Offline tests: `python3 tests/test_models.py`.


## Watchlist price-target alerts + opening/closing capture
Star any bet from an open game (⭐ Watchlist expander on Tonight) with a target
price — American odds (alert at that price or better) or Kalshi cents (alert
when the ask is at/under it). The scheduled 30-minute pull checks tracked
games at least every 30 minutes and sends an ntfy push on a hit, with a
12-hour cooldown per entry unless the price improves materially, so it
doesn't spam. Uses the existing `NTFY_TOPIC` secret; no new secrets.

One-time setup: run `supabase/schema.sql` in Supabase's SQL editor — the
full idempotent schema for all 13 tables (safe to re-run; it adds any
missing columns/indexes and locks RLS down to the service key). The older
`supabase/watchlist.sql` / `supabase/backfill_5wk.sql` are subsets kept for
reference. Until the schema is run the panel says the table isn't set up
and the pull skips watchlist checks.

Opening/closing lines: opening a game records it in `props_tracked_games`;
the first board pull's snapshots are its opening line (use 📜 Add opening
lines for the true historical opener — that costs credits, so it stays
manual). The scheduled pull then forces a pre-game board refresh for
clicked/watchlisted games inside `PREGAME_MIN`, so a closing snapshot is
always captured for CLV without manual entry.

Tonight digest: PLAY / HIGH % / pending counts, steam (line moving with a
side) and possible stale-book flags, and remaining API credits at the top of
Tonight. Flags are display-only; they don't change verdicts or probabilities.

## Books and bet links
"Best price" only counts books you can use: by default the seven licensed in Massachusetts. Change it in ⚙️ Settings →
Books you can bet at (for example add BetRivers for a trip to New York). Pulls ask The Odds API for bet links
(`includeLinks`); **Open** buttons go to the betslip, market or game page, whichever the book gives. **Placed** saves the bet.

## Bankroll & exposure
Set bankroll, unit dollars, and caps in ⚙️ Settings (saved in the existing
`props_settings` table as JSON — no new table or migration). Kelly units
convert to a suggested dollar stake, clipped by your max-bet % and
max-open/day % caps. Tonight and Record show open exposure (total, by game,
by player, by market — parlay stakes split equally across distinct
games/players/markets so breakdowns sum to the total) with warnings when
tickets stack the same game/player or a ticket has correlated same-game
legs. Record adds a bankroll curve from graded tickets/bets with ROI and
max drawdown. Logic is pure in `bankroll.py`; tests:
`python tests/test_bankroll.py`.

## BettingPros projections (collection only)

`jobs/bp_pull.py` (workflow **BettingPros projections**, about 11 AM, 4 PM and 6 PM Eastern) saves
BettingPros' projection for each prop to `props_bp_projections`. Nothing in the app reads it yet:
their API has no history, so the only fair test is to collect their pre-game numbers now and score
them against ours once props are graded: `python scripts/bp_eval.py NBA 30`.

Setup: add a GitHub secret `BETTINGPROS_API_KEY` (never in a file or chat). The job does nothing
until it exists. The Free plan hides their picks (probability comes back empty), so the test needs
Plus or Elite. Requests stay under 90 a day. The docs name only market id 157; to ask for more
markets, save a list in the `bp_market_ids_v1` setting, e.g. `{"NBA": [157, 151], "NFL": [...]}`.
`bp_eval.py` works out which of our markets each id is by matching lines.

BettingPros in the learner: each prop with a BettingPros pick on the same line gets their chance stamped
(`_meta_bp_prob`, with our number before it in `_meta_p_pre_bp_share`). `learn.fit_bp_share` picks a share of the
shipped chance per sport on older graded props and keeps it only when the newest ~30% agree (`pick_blend`, capped at
50%). Props priced before the stamp existed use their last pull before tip. The share is 0 until that test passes;
the Record screen's "What it learned" says how many graded props it has with their pick.
