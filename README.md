# Props AI
Betting AI built with Streamlit.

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
