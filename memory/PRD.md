# PropEdge — PRD

## Original problem
Mobile app that combines public player & team data to give a % chance a player hits a prop line (e.g. 3+ threes NBA, 2+ SOG NHL), checking home/away edge, performance vs opponent, recent form and injuries. User choices: ESPN public data (no key), NBA+NHL+NFL+MLB, stat model, saved picks watchlist, dark sportsbook style.

## Architecture
- FastAPI backend (server.py): ESPN public endpoints (search, athlete, gamelog current+previous season, team schedule, league injuries, teams), 10‑min in-memory cache. Mongo `picks` collection.
- Model: blended weighted probability = recency-weighted projection (Poisson for counts / Normal for yardage & points) 30% + last5, last10, 2-season, home/away split, vs-opponent hit rates (sample-shrunk weights) + injury adjustments (own status, teammates out, opponent players out). Optional American odds → implied % and edge; fair odds.
- Expo Router app: tabs (Props, Picks; NativeTabs on iOS 26+), player screen /player/[league]/[id].

## Implemented (Dec 2026)
- Player search per league, player profile with injury banner + next game auto-filled
- Prop builder (market, line, over/under, venue, opponent, odds) → hit % gauge, check breakdown, injury notes, 15-game log
- Saved picks with auto-settlement (hit/miss) from game logs, record & hit rate, filters, delete

## Iteration 2 (Dec 2026)
- Today's Top Edges tab: DraftKings player-prop lines via ESPN core API (est. -110 when prices not posted), every prop run through model in background (progressive, 20-min cache), ranked by edge; tap opens player screen pre-filled and auto-calculated
- Defense matchup check: opponent's allowed stat to position group (last 6 games box scores) vs league baseline (last 4 days / 14 for NFL) → dampened projection scaling
- DNP filter (all-zero games dropped), role-change guard (line far from history → blend toward market)
- Parlay builder in Picks (combined %, fair odds, book odds, edge, same-game warning)
- Shareable pick card (view-shot + expo-sharing; native only)

## Iteration 3 (Dec 2026)
- Role & minutes check (NBA min, NHL TOI, MLB AB/BF, NFL snap share via nflverse CSV)
- Weather check for outdoor NFL/MLB (ESPN venue indoor flag + Open-Meteo forecast at game hour)
- Starters: NHL probable goalies (ESPN) + opposing goalie save% adj; goalie/pitcher starter confirmation; MLB batter-vs-pitcher (MLB Stats API)
- Multi-book comparison via The Odds API (ODDS_API_KEY), BooksPanel on player screen, tap to use line/odds
- ESPN request de-dup for in-flight calls

## Iteration 4 (Dec 2026)
- Emergent Google sign-in gating the app; picks scoped per user (Bearer auth)
- PropEdge Pro (RevenueCat, entitlement `pro`, $9.99/mo, $79.99/yr): top 5 edges locked for free users, paywall, restore, account screen
- Smart default lines (/api/suggested-line: DraftKings via ESPN, else last-10 median)
- Best sportsbook price on top 10 slate props (Odds API)
- Lineup check: NBA starters (ESPN box score), MLB batting order (MLB Stats API)
- Fixed RevenueCat identity linking (logIn customerInfo + app-user id) and paywall state refresh after purchase/restore

## Backlog
- P1: Today's slate (all games + top edges), parlay combined %, minutes/usage trends
- P2: Linemate-like trend cards, opponent defense rank vs position, alerts on injury changes
