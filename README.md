# Props AI
Betting AI built with Streamlit.

## Where the data comes from
- **Odds** – The Odds API (US books + Pinnacle). No-vig fair odds from a sharp-weighted consensus, best price across books, and EV.
- **Injuries** – ESPN injury reports for the teams you scan.
- **Game info** – ESPN scoreboard: venue, indoor/outdoor, team records, probable pitchers.
- **Weather** – Open-Meteo kickoff-hour forecast for outdoor NFL/MLB games (wind, rain, cold).
- **Rest** – Back-to-back detection for NBA/NHL.
- **News** – ESPN headlines mentioning the teams/players on your board.
- **AI breakdown** – Gemini with Google Search: lineups, practice reports, line movement, form, matchups, refs/umps.

Picks hit by injury, weather or back-to-back get an automatic ⚠️ alert.

## Secrets
`ODDS_API_KEY` and `GEMINI_API_KEY` in `.streamlit/secrets.toml` (or Streamlit Cloud secrets).
