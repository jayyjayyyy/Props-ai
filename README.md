# Props AI

Betting research for NBA, NHL, NFL, college football and college basketball.

## Android app (`android/`)

Pick a league and a game, then run the checks. Every player prop and team bet (moneyline, spread, game total, team totals) in that game is put through:

- **Last 5 and last 10:** how often the player or team cleared tonight's exact line.
- **This season:** season hit rate.
- **Home / road:** hit rate at the same kind of venue as tonight.
- **Head-to-head:** hit rate against tonight's opponent, this season and last.
- **Fair odds:** each sportsbook's price with its cut removed, averaged across books.
- **Line shopping:** the best price across books.
- **Expected value:** our probability against that best price.

Each prop gets a probability, an EV and a grade (A, B, C or PASS). Tap any prop for every check, both sides and every book's price. Add props to the **Parlay** tab to see the chance that every leg hits, the combined odds and payout, and the parlay's EV.

How the probability is built (`Model.kt`): the checks are weighted (season 30%, last 10 25%, last 5 15%, home/road 15%, head-to-head 15%), small samples are pulled toward the books' fair odds, then the result is blended 60% stats / 40% fair odds.

**Data:** lines from [The Odds API](https://the-odds-api.com) (your key, entered in the app's Settings; listing games is free, checking a game costs about 9 credits). Stats from ESPN's public data, no key needed. Injuries and lineups aren't modeled.

**Install:** every push to `main` that changes `android/` builds the app and posts it on the **latest** release as `Props-AI.apk`.

## Streamlit app (`app.py`)

The original web version: ranks picks by sportsbook consensus and asks Gemini for a write-up. Run with `streamlit run app.py` and `ODDS_API_KEY` / `GEMINI_API_KEY` in Streamlit secrets.

Estimates only, not guarantees. Bet responsibly. 1-800-GAMBLER.
