# Props AI
Betting AI built with Streamlit.

## How it works
1. **Tonight** lists the day's games (free call, no API credits).
2. Tap a game: every player's over/under fair chance, every book's best price, and each
   side run through **the 5 gates**:
   - **Lineup** – questionable = *NO BET – PENDING NEWS*; NHL goalies must be confirmed.
   - **Price** – at least +2.5% EV and the market not moving against it (shows the price
     needed, incl. max Kalshi cents after fees, when it fails).
   - **Matchup** – last 10, home/away split and this season vs tonight's opponent vs break-even.
   - **Situation** – back-to-backs, wind/rain/cold.
   - **Risk** – devil's-advocate list + ¼ Kelly sizing capped at 2 units.
3. ✅ PLAY = passes all 5. 🔥 HIGH % = high market chance and clears matchup + situation, but
   the price is short. Both are logged and graded in the track record (with closing line value).

## How the probabilities are built
- **Odds** – The Odds API: US books, plus Pinnacle (toggle) and exchanges like Kalshi/Novig (toggle).
- **Power no-vig** – removes the books' cut the way books actually charge it (more on longshots).
- **Sharp weighting** – Pinnacle and exchanges count more in the consensus.
- **Stale filter** – drops any book price that hasn't updated in N minutes.
- **Line matching** – books hanging different lines (265.5 vs 270.5) are converted to the same line, so every book counts.
- **EV** – fair probability vs the best available sportsbook price.

## What else it checks
- Injuries, game info, back-to-backs and news (ESPN), weather at kickoff (Open-Meteo).
- **Line movement** – opening vs current fair odds and lines (needs Supabase).
- **Recent form** – each player's last 10 games vs the line (ESPN game logs).
- **AI breakdown** – Gemini + Google Search for lineups, practice reports, sharp money, matchups.

## Track record (needs Supabase)
Every pick shown is logged, auto-graded from ESPN final scores/box scores, and scored for
calibration (hit rate vs predicted, Brier score, ROI, per-market and per-book accuracy).

## Secrets
```toml
ODDS_API_KEY = "..."
GEMINI_API_KEY = "..."
SUPABASE_URL = "https://kklcefbfxhyuctpotipw.supabase.co"
SUPABASE_KEY = "sb_secret_..."   # the SECRET key - never the publishable one
```
